"""Allow running KUDOS with `python3 -m kudos`."""

from kudos.ui.app import KudosApp

if __name__ == "__main__":
    KudosApp().run()