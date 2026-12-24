# API of Token budgeter

Create a key on the account page and send it as `Authorization: Bearer <key>`. Errors have a `code` and a `message` that can be shown to people. A running service describes every field at `/docs`.

| Status | Meaning |
|---|---|
| 202 | Accepted; the result follows in the background |
| 401, 403 | Not signed in, or not allowed |
| 402 | A limit of the plan is reached |
| 404 | Not found, also for things of other customers |
| 409 | Somebody else changed it first |
| 422 | The input cannot be used; the message says why |
| 429 | Too many requests; `Retry-After` says how long to wait |

## Token budgeter

| Route | What it does |
|---|---|
| `POST /api/v1/token-budgeter/logs` | A JSONL or CSV file up to 5 MB, one row per model call: ts, model, input_tokens, output_tokens (feature, cache_read_input_tokens, cache_creation_input_tokens, prefix_id, prefix_tokens). It is read in the background: read the log until its status is no longer `reading`. Only totals are kept. |
| `GET /api/v1/token-budgeter/logs` | The newest first. Continue with `before` and the last id. |
| `POST /api/v1/token-budgeter/logs/sample` | Four weeks of an invented company, to try the product with. |
| `GET /api/v1/token-budgeter/logs/{log_id}` | The status, the totals per feature, model and day, what a cache would save, and the advice. |
| `DELETE /api/v1/token-budgeter/logs/{log_id}` | Deletes the totals and the advice of this log. |
| `GET /api/v1/token-budgeter/logs/{log_id}/forecast` | The spend for the days that follow the last day of the log, with a rough range. Needs 7 days. |
| `POST /api/v1/token-budgeter/logs/{log_id}/advice` | Sends the totals to the AI. Read the log until `advice_status` is no longer `working`. |
| `GET /api/v1/token-budgeter/prices` | The built-in prices and your own, in US dollars per million tokens. |
| `PUT /api/v1/token-budgeter/prices` | Add or change your own price of a model. Used for logs that are uploaded from now on. |
| `DELETE /api/v1/token-budgeter/prices` | Deletes your own price. A built-in price for the model is used again. |

## Sign in

| Route | What it does |
|---|---|
| `POST /api/v1/auth/register` | Create an account and an organization. Always answers the same, also when the address is known. |
| `POST /api/v1/auth/verify` | Confirm an email address with the token from the message. |
| `POST /api/v1/auth/login` | Sign in and get the session cookie. |
| `POST /api/v1/auth/logout` | End this session. |
| `POST /api/v1/auth/request-reset` | Send a link for a new password, if the account exists. |
| `POST /api/v1/auth/reset` | Choose a new password with the token from the message. Ends every session. |
| `POST /api/v1/auth/accept-invitation` | Join an organization with the token from the invitation. |

## Account

| Route | What it does |
|---|---|
| `GET /api/v1/account/me` | Who is signed in, and for which organization. |
| `GET /api/v1/account/members` | The people in your organization. |
| `POST /api/v1/account/invitations` | Invite somebody by email. Needs the admin role. |
| `DELETE /api/v1/account/members/{user_id}` | Remove somebody from your organization. Needs the admin role. |
| `GET /api/v1/account/api-keys` | Your organization's API keys, without the keys themselves. |
| `POST /api/v1/account/api-keys` | Create a key for your own programs. It is shown only once. |
| `DELETE /api/v1/account/api-keys/{key_id}` | Make a key useless at once. |
| `GET /api/v1/account/ai-usage` | AI cost of your organization this month, and its limit. |
| `GET /api/v1/account/history` | The latest 100 changes to members, keys and plan. |
| `GET /api/v1/products` | The products of this service. |
