# Tax Buddy

Projects federal and California income tax for 2025 to 2027. The app is one page, `index.html`, and runs entirely in the browser.

## Start from last year's return

`read_return.py` reads the PDF of a filed return on your own computer and saves a baseline file with the amounts.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 read_return.py ~/Documents/2025_federal.pdf ~/Documents/2025_california.pdf
```

1. Compare the amounts it prints with your return. Fix any by typing, for example, `wages=98000`.
2. Press Enter to save `2025_baseline.json` beside the PDF.
3. Open the app and select **Load baseline file**.

The app saves last year as a scenario, checks its own result against the tax on your return, and starts the new year with last year's income and deductions. Payments start blank.

## Limits

- Needs a PDF with real text. Run scans through `ocrmypdf` first.
- Built for the 2025 forms. Always check the amounts before saving.
- A planning estimate, not tax advice.

## Privacy

Keep returns and baseline files out of this repository. `.gitignore` blocks PDF, JSON, CSV and Excel files as a backstop.
