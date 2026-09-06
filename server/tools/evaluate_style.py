import argparse
from inkflow.services.style.evolution import run_evolution


def main():
    parser = argparse.ArgumentParser(description="Run style evolution")
    parser.add_argument("--limit", type=int, default=30, help="Feedback limit")
    args = parser.parse_args()
    run_evolution(feedback_limit=args.limit)
    print("Evolution complete")


if __name__ == "__main__":
    main()
