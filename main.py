import sys
from dotenv import load_dotenv
from debate import run_debate


def main():
    load_dotenv()
    if len(sys.argv) > 1:
        topic = " ".join(sys.argv[1:])
    else:
        topic = input("Enter debate topic: ").strip()
        if not topic:
            print("No topic provided.")
            sys.exit(1)

    try:
        run_debate(topic)
    except RuntimeError as exc:
        print(exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
