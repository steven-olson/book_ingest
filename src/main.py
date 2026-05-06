"""Default entry: `python -m src` launches the Textual UI."""
from src.ingest import PdfIngestOrchestrator
from src.ui_textual.app import main

if __name__ == "__main__":

    #PdfIngestOrchestrator("../pdfs/less_than_nothing.pdf").run()
    print
    main()

