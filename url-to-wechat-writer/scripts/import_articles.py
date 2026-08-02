import argparse
from app.services.style_service import StyleService


def main():
    parser = argparse.ArgumentParser(description="Import local articles into style library")
    parser.add_argument("directory", help="Directory path containing .md/.txt/.html files")
    args = parser.parse_args()
    count = StyleService().import_articles_from_directory(args.directory)
    print(f"Imported {count} articles")


if __name__ == "__main__":
    main()
