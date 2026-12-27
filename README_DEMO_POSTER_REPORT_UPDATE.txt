SMARTSHOP MANAGER v2 — POSTER + REPORTS UPDATE

This package is based on the first SmartShop_Manager_v2_Demo_Update.zip package.
It keeps the existing six-file Streamlit/Python project and adds the requested
poster and report usability improvements.

WHAT CHANGED
1. Promo Poster Studio
   - Redesigned 1080 x 1350 PNG poster layout.
   - Three colour styles: Royal Blue, Fresh Green, Festive Orange.
   - Shop initials/branding, headline, product name, offer price, custom message,
     and shop contact details.
   - If a product has a real uploaded photo, the poster uses that photo.
   - If no photo exists, it creates a category illustration and labels it
     ILLUSTRATION. It does NOT pretend to be a real branded product photograph.

2. Reports & Business Records
   - Added a separate Reports tab.
   - Shows sales total, completed bill count, average bill, and a readable bill table.
   - Moved spreadsheet export out of the poster page.
   - Download button is labelled for Excel / Google Sheets, with plain-language
     instructions. The file format is CSV internally, but users do not need to
     understand CSV to view the on-screen report.
   - Worker report rows do not show profit; owner report rows do.

FILES INCLUDED
- shop_app.py
- auth_roles.py
- storage_engine.py
- ui_theme.py
- languages.py
- requirements.txt

TESTS PERFORMED HERE
- Python syntax compilation passed for all five .py files.
- Poster helper generated valid 1080 x 1350 PNGs for uploaded-photo, fallback
  illustration, and no-photo cases.
- Report export helper test confirmed owner profit column is present and worker
  profit column is omitted.

NOT TESTED
- Full Streamlit browser interaction or deployment was not run in this environment
  because Streamlit is not installed here. Please test on the deployed site after
  uploading the files.

PHONE UPLOAD INSTRUCTIONS
1. Download and extract this ZIP on the phone.
2. Open the GitHub repository folder that already contains shop_app.py.
3. Upload the six included files into that same folder (not into a new folder).
4. Commit the changes. GitHub will replace files with matching names.
5. Wait for Streamlit Cloud to redeploy, then test the poster and Reports tab.
6. Keep a backup of the repository before replacing files.
