SMARTSHOP MANAGER v2 — CONSOLIDATED RE-DEMO NOTES

FEATURES RETAINED
1. Owner and Worker sign-in with shop-scoped records.
2. Product catalogue with sample Indian retail products and product image URLs. Sample prices and quantities are editable demonstration values.
3. Dashboard for sales, low stock and expiry information.
4. POS billing, held bills, payment modes, stock deduction and bill history.
5. PDF receipt download and browser print dialog. The browser controls printer selection; silent printing is not guaranteed.
6. PDF sales report and genuine Excel workbook (.xlsx) with Sales Summary and Sold Items sheets; CSV export remains available.
7. Partial item returns, refund recording and stock restoration.
8. Owner-created Worker IDs and password/PIN management, plus a WhatsApp invitation link with a pre-filled message. The owner reviews and sends the message; the app does not claim automatic delivery.
9. Product photo upload and promotional poster generation. Sample products include remote photo URLs and a separate editable sample_products.json catalogue.
10. JSON backup and restore as optional manual tools.

STORAGE DESIGN
- The application keeps its existing Python + JSON data structure.
- When Supabase credentials are configured, the JSON document is stored as JSONB in Supabase PostgreSQL. This survives Streamlit sleep/restart because the database is separate from the Streamlit process.
- Completed bills use a database-side transaction that checks current stock, updates stock and sold quantities, and appends the bill together. Concurrent sales are serialized by a database row lock.
- Other whole-document edits use revision checking. If another session saved first, the stale save is rejected and the user is asked to refresh/retry rather than silently overwriting newer data.
- The signed-in view refreshes every 10 seconds to show changes saved from another device.
- If Supabase credentials are absent, the app uses local JSON plus a local backup. This is a demo/local fallback only; hosted Streamlit local files are not guaranteed to persist across sleep/restart/redeployment.
- If Supabase setup/connection fails during initial load or a normal save, the app switches to local JSON demo mode so the interface, product management and billing remain usable. A prominent warning states that cloud persistence is inactive and hosted local files may not survive restart. Do not treat this fallback as permanent storage.
- If a cloud sale transaction fails after cloud mode was active, the sale is not silently retried in local mode because the database may have committed while the response was interrupted. The app reports that the sale was not confirmed; verify the latest bill list before retrying.
- Follow SUPABASE_SETUP_GUIDE.txt and run supabase_setup.sql before claiming permanent hosted cloud storage.

DEMO LOGIN
Owner: demo_shop / owner123
Worker: worker_1 / demo123
Change demonstration credentials before real business use.

KNOWN LIMITATIONS
- Automatic SMS/email sending and WhatsApp Business API delivery are not implemented. WhatsApp invitation uses the owner's device/browser via a wa.me link; no fixed phone number or phone number is stored in source code. The worker's temporary password is intentionally not embedded in the message and should be shared separately.
- The sample product photo references are remote URLs, not bundled third-party image files. Retailer hosts may block or change URLs; the app has a neutral category fallback. Shop-owned product photos can be uploaded through Product Management and stored with product data. The environment used to prepare this package could not retrieve/verify third-party photo binaries, so no unverified copies are claimed as bundled.
- The current cloud design keeps one JSONB document for compatibility with the existing app. Sale transactions are protected, but other edits use optimistic revision checks and may ask the user to refresh/retry after a simultaneous update. A large, high-volume production POS should later move to normalized tables and per-shop authorization policies.
- Local JSON mode on hosted Streamlit is not permanent storage. Configure Supabase for persistent hosted use.
- Browser printing requires the user to select a printer or Save as PDF. The app cannot guarantee silent printing.

VERIFICATION STATUS
- Python syntax compilation passed for all five Python modules. Local JSON save/load and one completed sale were exercised; bad Supabase configuration fallback was also exercised. Streamlit itself was not installed in the package-building environment, so a full UI run was not possible here.
- A real Supabase project, deployed browser session, external image hosts and physical printer require separate live tests. Do not describe those as verified until tested.

LOCAL VERIFICATION COMPLETED FOR THIS SOURCE PACKAGE
- Python compilation passed for all five Python modules.
- Local JSON save/load and one completed sale were exercised; stock decreased from 16 to 15 as expected.
- Invalid/unavailable Supabase configuration triggered local demo fallback and a storage warning instead of stopping the app.
- The editable sample catalogue loads 15 product records from sample_products.json.

NOT LIVE-VERIFIED
- The SQL functions have not been executed against the user's own Supabase project.
- A live Streamlit Cloud deployment, live image-host access, and a physical printer were not tested from this environment.
- Before external evaluation, run the Supabase SQL setup, configure Secrets, and perform the two-browser sale test described in SUPABASE_SETUP_GUIDE.txt.
