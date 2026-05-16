import json
import os
from datetime import datetime
from pathlib import Path
from typing import TypedDict

from openai import OpenAI
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from agents import DebateAgent

console = Console()

CHATGPT_MODEL = "gpt-5.4-nano"
DEEPSEEK_MODEL = "deepseek-chat"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
MODERATOR_MODEL = "gpt-4o"  # fast, cheap — runs after every round
JUDGE_MODEL = "o3"  # reasoning model — runs once at the end
MAX_ROUNDS = 6
RESULTS_DIR = Path("results")


class TranscriptTurn(TypedDict):
    speaker: str
    message: str


def required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def build_clients() -> tuple[OpenAI, OpenAI]:
    openai_client = OpenAI(api_key=required_env("OPENAI_API_KEY"))
    deepseek_client = OpenAI(
        api_key=required_env("DEEPSEEK_API_KEY"),
        base_url=DEEPSEEK_BASE_URL,
    )
    return openai_client, deepseek_client


def should_continue(
    topic: str, last_two: list[TranscriptTurn], openai_client: OpenAI
) -> tuple[bool, str]:
    formatted = "\n\n".join(f"[{t['speaker']}]: {t['message']}" for t in last_two)
    prompt = (
        f'You are a debate moderator. The topic is: "{topic}"\n\n'
        f"Here are the two most recent exchanges:\n\n{formatted}\n\n"
        "Decide whether the debate should continue. Stop if: arguments are becoming "
        "repetitive, either side has clearly conceded, or the exchange has devolved "
        "into pleasantries. Respond with JSON only: "
        '{"continue": true/false, "reason": "one sentence"}'
    )
    response = openai_client.chat.completions.create(
        model=MODERATOR_MODEL,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    try:
        data = json.loads(response.choices[0].message.content or "{}")
    except json.JSONDecodeError:
        return True, "Moderator returned invalid JSON; continuing debate."

    keep_going = data.get("continue", True)
    reason = data.get("reason", "")
    return keep_going if isinstance(keep_going, bool) else True, str(reason)


JUDGE_PROMPT_TEMPLATE = """\
你是一位严格公正的辩论裁判。请阅读以下辩论记录，并按照规定的评分体系给出详细点评。

**辩论主题：** {topic}

**辩论记录：**

{transcript}

---

请按以下四项标准，分别对正方（ChatGPT）和反方（DeepSeek）进行评分。

## 评分标准（每项满分 10 分）

| 标准 | 评分说明 |
|------|----------|
| 论点强度 | 论点是否有逻辑、层次分明、有实质深度，而非重复空洞 |
| 证据运用 | 是否援引具体事实、法律条文、数据或权威来源加以支撑 |
| 反驳质量 | 是否直接回应并有效驳斥对方的核心论点，而非回避 |
| 说服力 | 整体表达是否清晰有力、有感召力，能够打动中立听众 |

---

请严格按照以下格式输出（请勿省略任何部分）：

## 正方评分（ChatGPT）

### 论点强度：X/10
**原文依据：**
- （直接引用原文中最能体现其论点质量的 1-2 句话）

**分析：**（2-3 句评价）

### 证据运用：X/10
**原文依据：**
- （引用其援引的具体证据或数据）

**分析：**（2-3 句评价）

### 反驳质量：X/10
**原文依据：**
- （引用其最有力或最薄弱的反驳）

**分析：**（2-3 句评价）

### 说服力：X/10
**原文依据：**
- （引用其表达最有感召力或最失分的部分）

**分析：**（2-3 句评价）

**正方总分：XX / 40**

---

## 反方评分（DeepSeek）

### 论点强度：X/10
**原文依据：**
- （直接引用原文）

**分析：**（2-3 句评价）

### 证据运用：X/10
**原文依据：**
- （引用）

**分析：**（2-3 句评价）

### 反驳质量：X/10
**原文依据：**
- （引用）

**分析：**（2-3 句评价）

### 说服力：X/10
**原文依据：**
- （引用）

**分析：**（2-3 句评价）

**反方总分：XX / 40**

---

## 总分对比

| 标准 | 正方（ChatGPT） | 反方（DeepSeek） |
|------|:--------------:|:---------------:|
| 论点强度 | X | X |
| 证据运用 | X | X |
| 反驳质量 | X | X |
| 说服力 | X | X |
| **总计** | **XX** | **XX** |

---

## 裁判结论

（综合以上评分，宣布获胜方。给出 3-5 句综合评语，指出双方最突出的优势与不足。并就双方观点给出总结陈词。）
"""


def judge_debate(
    topic: str, transcript: list[TranscriptTurn], openai_client: OpenAI
) -> str:
    formatted = "\n\n".join(f"[{t['speaker']}]: {t['message']}" for t in transcript)
    prompt = JUDGE_PROMPT_TEMPLATE.format(topic=topic, transcript=formatted)
    response = openai_client.chat.completions.create(
        model=JUDGE_MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    return (response.choices[0].message.content or "").strip()


def save_results(
    topic: str, transcript: list[TranscriptTurn], verdict: str, started_at: datetime
) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    timestamp = started_at.strftime("%Y%m%d_%H%M%S")
    path = RESULTS_DIR / f"{timestamp}.md"

    lines = [
        "# 辩论记录",
        "",
        f"**主题：** {topic}",
        f"**时间：** {started_at.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "---",
        "",
    ]
    for turn in transcript:
        lines += [f"### {turn['speaker']}", "", turn["message"], ""]
    lines += ["---", "", "## 裁判点评", "", verdict]

    path.write_text("\n".join(lines), encoding="utf-8")
    console.print(f"\n[dim]结果已保存至 {path}[/dim]")
    return path


def run_debate(topic: str):
    openai_client, deepseek_client = build_clients()
    started_at = datetime.now()

    pro_agent = DebateAgent("ChatGPT", CHATGPT_MODEL, openai_client, "FOR", topic)
    con_agent = DebateAgent(
        "DeepSeek", DEEPSEEK_MODEL, deepseek_client, "AGAINST", topic
    )

    transcript: list[TranscriptTurn] = []

    console.print(Rule(f"[bold yellow]Debate Topic: {topic}"))
    console.print()

    # --- Opening statements (no opponent argument exists yet) ---
    console.print(Rule("开篇陈词", style="yellow"))
    pro_opening = pro_agent.open()
    transcript.append({"speaker": "ChatGPT（正方）", "message": pro_opening})
    console.print(
        Panel(pro_opening, title="[green]ChatGPT — FOR[/green]", border_style="green")
    )

    con_opening = con_agent.open()
    transcript.append({"speaker": "DeepSeek（反方）", "message": con_opening})
    console.print(
        Panel(
            con_opening,
            title="[red]DeepSeek — AGAINST[/red]",
            border_style="red",
        )
    )

    last_message = con_opening

    # --- Main debate rounds ---
    for round_num in range(1, MAX_ROUNDS + 1):
        console.print(Rule(f"Round {round_num}", style="dim"))

        pro_reply = pro_agent.respond(last_message)
        transcript.append({"speaker": "ChatGPT（正方）", "message": pro_reply})
        console.print(
            Panel(pro_reply, title="[green]ChatGPT — FOR[/green]", border_style="green")
        )
        last_message = pro_reply

        con_reply = con_agent.respond(last_message)
        transcript.append({"speaker": "DeepSeek（反方）", "message": con_reply})
        console.print(
            Panel(
                con_reply,
                title="[red]DeepSeek — AGAINST[/red]",
                border_style="red",
            )
        )
        last_message = con_reply

        if round_num < MAX_ROUNDS:
            keep_going, reason = should_continue(topic, transcript[-2:], openai_client)
            if not keep_going:
                console.print(f"\n[dim]主持人终止辩论：{reason}[/dim]\n")
                break

    # --- Closing statements ---
    console.print(Rule("总结陈词", style="yellow"))
    transcript_text = "\n\n".join(
        f"[{t['speaker']}]: {t['message']}" for t in transcript
    )

    pro_close = pro_agent.close(transcript_text)
    transcript.append({"speaker": "ChatGPT（正方·总结）", "message": pro_close})
    console.print(
        Panel(
            pro_close,
            title="[green]ChatGPT — 总结陈词[/green]",
            border_style="green",
        )
    )

    con_close = con_agent.close(transcript_text)
    transcript.append({"speaker": "DeepSeek（反方·总结）", "message": con_close})
    console.print(
        Panel(
            con_close,
            title="[red]DeepSeek — 总结陈词[/red]",
            border_style="red",
        )
    )

    # --- Judge ---
    console.print(Rule("[bold magenta]Judge's Verdict[/bold magenta]"))
    console.print("[dim]正在等待 o3 裁判评分，请稍候…[/dim]\n")
    verdict = judge_debate(topic, transcript, openai_client)
    console.print(
        Panel(verdict, title="[magenta]Judge (o3)[/magenta]", border_style="magenta")
    )

    save_results(topic, transcript, verdict, started_at)
