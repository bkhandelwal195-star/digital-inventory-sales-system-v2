# SmartShop Manager v2

**Digital Inventory and Sales Management System** — a Python and Streamlit academic project.

## Features
- Shop-based Owner and Worker sign-in with role restrictions.
- Product catalogue, stock management, expiry and low-stock alerts.
- POS billing with Cash, UPI and Split payment modes, held bills, editable cart quantities, item removal, PDF receipts and a browser Print button.
- Sales history, item returns/refunds, CSV, Excel and PDF reports.
- Purchase-cost review flags prevent unknown worker-entered costs from being presented as confirmed profit.
- Product photo upload and Pillow-based promotional poster generation.
- Manual JSON backup and restore.

## Technology
- Python 3.11+
- Streamlit
- JSON file storage for local/demo mode
- Optional Supabase PostgreSQL JSONB storage for hosted persistence
- Pillow, ReportLab and openpyxl

The app keeps the same Python data structure in both storage modes. Supabase is optional so the existing local/demo workflow remains available. When Supabase credentials are configured, cloud errors do not silently fall back to a separate local file.

## Run locally

```bash
pip install -r requirements.txt
streamlit run shop_app.py
```

Without Supabase credentials, the app uses `smartshop_data.json` in the project directory. This is suitable for local testing/demo use, not durable multi-user hosting.

## Optional Supabase setup
1. Create a Supabase project.
2. Run the complete `supabase_setup.sql` in the Supabase SQL Editor.
3. Add `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` to Streamlit server-side Secrets.
4. Restart the app and test with a separate test shop before using any important data.

Never commit `.streamlit/secrets.toml`, `.env` files, service keys or shop data. See `SUPABASE_SETUP_GUIDE.txt`.

## Demo credentials
For a freshly initialized demo shop only:
- Shop ID: `demo_shop`
- Owner password: `owner123`
- Worker ID: `worker_1`
- Worker password/PIN: `demo123`

These are public demonstration credentials and are not suitable for real business use. Existing demo data is not automatically overwritten or reseeded.

## Important limitations
- Local JSON files on Streamlit Community Cloud are not durable across instance replacement, restart or redeployment. Configure Supabase for persistent hosted storage.
- Supabase stores the current app data structure as one JSONB document. Completed sales use a database transaction and row lock; other edits use optimistic revision checks. This is not a normalized high-volume POS database.
- WhatsApp and email invitations are prepared for the owner to review and send; automatic delivery is not implemented.
- Product image URLs are remote references; this repository does not bundle verified third-party product photographs. Users can upload shop-owned product photos.
- POS receipts and filtered sales reports include a Print button that opens the browser's print dialog. PDF downloads remain available as an alternative.

## Verification
See `README_REDEMO_JAN_2027.txt` for the checks performed and the items requiring live deployment verification.
