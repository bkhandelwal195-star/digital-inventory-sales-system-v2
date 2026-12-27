SMARTSHOP MANAGER v2 - DEMO UPDATE

FILES
- shop_app.py
- auth_roles.py
- storage_engine.py
- ui_theme.py
- languages.py
- requirements.txt

WHAT CHANGED
- Replaced the old promo badge-only preview with a generated 1080 x 1350 PNG poster.
- Poster includes shop name, product photo when available, product name, optional offer price, promo line and shop contact.
- Added a Download Poster (PNG) button.
- Poster generation uses Pillow; no external AI key/service is required.

BEFORE UPLOADING
1. Make a backup branch or download a ZIP of the current GitHub repository.
2. Keep the same six files together in the repository root.
3. Upload/replace these six files. Do not delete any existing assets folder if the repository has one.
4. Commit the changes and allow Streamlit Community Cloud to redeploy.
5. Open the deployed app and test the demo owner login, inventory, billing, and poster download.

DEMO LOGIN (only if the app's demo shop is freshly initialized)
Shop/User ID: demo_shop
Owner password: owner123
Worker ID: worker_1
Worker password/PIN: demo123

IMPORTANT LIMITATION
The project still uses local JSON-file storage. Streamlit cloud local files are not a durable production database and may not reliably synchronize concurrent users. Use this release for a controlled college demo, not real shop operations or sensitive customer data.

TESTING
Python syntax compilation and Pillow poster generation were tested locally. A full Streamlit end-to-end run was not performed in this environment because Streamlit is not installed here. Verify the deployed app after upload.
