# Deploy JENNY to Railway from GitHub

1. Extract the deploy ZIP into a new directory. Create an empty private GitHub repository and push the extracted source. The ZIP includes the synthetic fixture, with no database or credentials.
2. In Railway, create a service from that repository. Keep the default Dockerfile start command and add a persistent volume mounted at `/data`. The image uses `JENNY_DB=/data/jenny.sqlite3`. Use one replica with SQLite.
3. Generate a password hash locally with `python app.py --hash-password`. Set the private Railway service variable `JENNY_ACCOUNTS_JSON` to JSON such as:

   ```json
   {"demo":{"password_hash":"PASTE_THE_GENERATED_HASH","role":"analyst","workspaces":["Synthetic SaaS demo","Synthetic Stripe sandbox","CRM fixture Freshworks"]}}
   ```

4. Generate a Railway public HTTPS domain and deploy. The app reads the assigned port and Railway domain. If using a custom public hostname, set `JENNY_PUBLIC_ORIGIN` to its full HTTPS origin with no trailing slash.
5. Confirm `/health` returns `{"ok":true}`. Open `/login`, sign in, and load a synthetic snapshot using the Stripe fixture or CRM fixture. Verify the snapshot survives a redeploy.

Keep real financial data and provider secrets out of this demo. The browser UI
is served by Railway on the same domain as the API.
