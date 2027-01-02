SMARTSHOP MANAGER v2 — CONSOLIDATED RE-DEMO NOTES

FEATURES
1. Owner and Worker sign-in with shop-scoped records.
2. Editable Indian retail demo catalogue in sample_products.json.
3. Dashboard with sales, stock and expiry information.
4. POS billing with Cash, UPI and Split payment modes, held bills, editable cart quantities, item removal, completed sales and stock deduction.
5. PDF receipt download plus a direct Print button in POS billing. The button opens the browser print dialog; the user chooses a printer or Save as PDF.
6. Sales reports with CSV, Excel (.xlsx) and PDF exports.
7. Partial item returns, refund recording and stock restoration.
8. Owner-created worker accounts and a WhatsApp/email invitation links. The owner reviews and sends the message in WhatsApp or their email app; automatic delivery is not implemented.
9. Product photo upload and Pillow-based poster generation with three colour themes.
10. JSON backup and restore.
11. Existing SKU editing with explicit stock replacement versus additive restock.
12. Typo-tolerant product search and date-filtered reports.
13. Bills containing products with unknown purchase costs are marked for Owner cost review; those products are excluded from known-cost profit calculations until reviewed.

STORAGE DESIGN
- The application retains the existing Python dictionary/JSON data structure.
- With no Supabase credentials, it uses local JSON plus a backup file. This is suitable for local/demo use. Local files on Streamlit Community Cloud are not durable across instance replacement, restart or redeployment.
- When SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are configured, the same JSON document is stored as JSONB in Supabase PostgreSQL. Completed sales use a database-side transaction and row lock; other edits use optimistic revision checks.
- If cloud credentials are configured but cloud setup or connectivity fails, the operation fails visibly. The app does not silently switch to a separate local data copy. Remove both cloud settings deliberately to use local JSON mode.
- The cloud design keeps one JSONB document for compatibility with the existing app. It is suitable for an academic demo and modest workflows, not a high-volume normalized enterprise POS.

DEMO LOGIN — FRESH DEMO SHOP ONLY
Owner: demo_shop / owner123
Worker: worker_1 / demo123
These are public demo credentials, not production credentials. Existing shop data is not automatically reseeded or overwritten.

KNOWN LIMITATIONS
- Automatic SMS/email and WhatsApp Business API delivery are not implemented.
- Sample product photos are remote URL references, not bundled third-party photo files. Upload shop-owned photos for dependable use.
- Native Streamlit layout is used without custom CSS/HTML. It is responsive within Streamlit's capabilities but does not provide fully separate native mobile and desktop applications.
- POS receipt and filtered sales report can be sent directly to the browser print dialog. PDF downloads are still available. Silent printing is not supported by normal browsers; the user must confirm the printer in the print dialog.
- Local JSON on Streamlit Community Cloud is not durable storage. Configure and verify Supabase for persistent hosted data.

VERIFICATION STATUS
Local checks completed: Python syntax compilation; JSON catalogue parsing; demo authentication; existing demo-data preservation; local JSON save/load; completed sale stock deduction; invalid sale rejection; configured-cloud failure with no local fallback; typo/partial search; and poster PNG generation in all three themes.

Not live-verified: full Streamlit browser workflow, actual Supabase SQL execution and multi-browser concurrency, Streamlit Cloud deployment, third-party image hosts, WhatsApp send action and physical printer. These require tests in the user's actual environment.
