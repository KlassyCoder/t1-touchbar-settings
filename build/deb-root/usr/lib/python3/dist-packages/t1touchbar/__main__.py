import sys

from t1touchbar.application import T1TouchBarApp


def main():
    app = T1TouchBarApp()
    return app.run(sys.argv[1:] or None)


if __name__ == "__main__":
    sys.exit(main())