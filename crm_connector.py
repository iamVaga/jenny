"""Read-only CRM transports and narrow agreement evidence adapters."""

import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from stripe_readonly import NoRedirect

PROVIDERS = {"hubspot", "salesforce"}
HUB_COMPANY = ("jenny_billing_customer_id",)
HUB_DEAL = ("dealstage", "hs_is_closed_won", "deal_currency_code", "jenny_subscription_id",
            "jenny_contract_id", "jenny_agreement_status", "jenny_recurring_price", "jenny_discounted_price",
            "jenny_interval", "jenny_effective_date", "jenny_amendment_status")
SF_ACCOUNT = ("Id", "SystemModstamp", "Jenny_Billing_Customer_ID__c")
SF_DEAL = ("Id", "AccountId", "IsWon", "SystemModstamp", "Jenny_Currency__c", "Jenny_Subscription_ID__c",
           "Jenny_Contract_ID__c", "Jenny_Agreement_Status__c", "Jenny_Recurring_Price__c",
           "Jenny_Discounted_Price__c", "Jenny_Interval__c", "Jenny_Effective_Date__c", "Jenny_Amendment_Status__c")


class ConnectorError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Reader:
    def __init__(self, provider, token, instance=None, opener=None, sleep=time.sleep):
        if provider not in PROVIDERS or not isinstance(token, str) or not token or not token.isascii() or not token.isprintable():
            raise ValueError("A server-side provider access token is required.")
        if provider == "hubspot":
            self.origin = "https://api.hubapi.com"
        else:
            if not re.fullmatch(r"https://[a-z0-9][a-z0-9.-]*\.my\.salesforce\.com", instance or ""):
                raise ValueError("Configure the Salesforce Developer Edition My Domain HTTPS origin.")
            self.origin = instance
        self.token, self.opener, self.sleep = token, opener or build_opener(NoRedirect), sleep

    def __call__(self, path, parameters=None):
        parsed = urlsplit(path)
        if parsed.netloc or parsed.scheme or parsed.fragment or not re.fullmatch(
            r"/crm/v3/objects/(?:companies|deals)|/services/data/v61\.0/query(?:/[A-Za-z0-9_-]+)?", parsed.path
        ):
            raise ConnectorError("failed", "Provider returned an unsupported pagination path.")
        request = Request(self.origin + path + ("?" + urlencode(parameters) if parameters else ""),
                          method="GET", headers={"Authorization": "Bearer " + self.token, "Accept": "application/json"})
        for attempt in range(4):
            delay = 2**attempt
            try:
                with self.opener.open(request, timeout=12) as response:
                    data = response.read(4_000_001)
                if len(data) > 4_000_000:
                    raise ConnectorError("partial", "Provider response exceeded the safe limit.")
                body = json.loads(data)
                if not isinstance(body, dict):
                    raise ConnectorError("partial", "Provider response format was invalid.")
                return body
            except HTTPError as exc:
                if exc.code in {401, 403}:
                    raise ConnectorError("reauthorize", "Authorization expired, was revoked, or lacks access.") from None
                if exc.code != 429 and not 500 <= exc.code < 600:
                    raise ConnectorError("failed", f"Provider read returned HTTP {exc.code}.") from None
                retry = exc.headers.get("Retry-After", "")
                if retry.isdigit():
                    if float(retry) > 30:
                        raise ConnectorError("failed", "Provider requested a longer retry window.") from None
                    delay = max(delay, int(retry))
            except (URLError, TimeoutError):
                pass
            except (ValueError, UnicodeError):
                raise ConnectorError("partial", "Provider returned an invalid response.") from None
            if attempt < 3:
                self.sleep(delay)
        raise ConnectorError("failed", "Provider retry budget exhausted.")


def pages(fetch, provider, collection):
    if provider == "hubspot":
        path = "/crm/v3/objects/" + collection
        params = {"limit": 100, "properties": ",".join(HUB_COMPANY if collection == "companies" else HUB_DEAL)}
        if collection == "deals":
            params["associations"] = "companies"
    else:
        path = "/services/data/v61.0/query"
        params = {"q": "SELECT " + ", ".join(SF_ACCOUNT if collection == "Account" else SF_DEAL) + " FROM " + collection}
    seen, cursors = {}, set()
    for _ in range(2000):
        page = fetch(path, params)
        records = page.get("results" if provider == "hubspot" else "records")
        if not isinstance(records, list):
            raise ConnectorError("partial", "Provider page omitted records.")
        for row in records:
            key = row["id" if provider == "hubspot" else "Id"]
            if not isinstance(key, str) or not key or key in seen:
                raise ConnectorError("partial", "Provider collection contained duplicate or invalid IDs.")
            seen[key] = row
        if provider == "hubspot":
            more = page.get("paging", {}).get("next")
            cursor = None if more is None else str(more["after"])
            if cursor is not None:
                params["after"] = cursor
        else:
            if type(page.get("done")) is not bool or (not page["done"] and not page.get("nextRecordsUrl")):
                raise ConnectorError("partial", "Provider omitted pagination state.")
            cursor = None if page["done"] else page["nextRecordsUrl"]
            if cursor is not None:
                if not re.fullmatch(r"/services/data/v61\.0/query/[A-Za-z0-9_-]+", cursor):
                    raise ConnectorError("partial", "Provider returned an unsupported query cursor.")
                path, params = cursor, None
        if cursor is None:
            return seen
        if cursor in cursors:
            raise ConnectorError("partial", "Provider cursor did not advance.")
        cursors.add(cursor)
    raise ConnectorError("partial", "Provider page limit reached.")


def collect(fetch, provider):
    """Project CRM rows into evidence. Deal amounts are deliberately excluded."""
    hub = provider == "hubspot"
    accounts = pages(fetch, provider, "companies" if hub else "Account")
    deals = pages(fetch, provider, "deals" if hub else "Opportunity")
    result = []
    for key, row in sorted(accounts.items()):
        attributes = row["properties"] if hub else row
        stamp = row["updatedAt"] if hub else row["SystemModstamp"]
        result.append([provider + ":account:" + key, provider, "account", key, key,
                       attributes.get("jenny_billing_customer_id" if hub else "Jenny_Billing_Customer_ID__c"),
                       stamp, stamp, *([""] * 10)])
    for key, row in sorted(deals.items()):
        attrs = row["properties"] if hub else row
        if hub:
            linked = row.get("associations", {}).get("companies", {})
            account_ids = {item["id"] for item in linked.get("results", [])}
            account = next(iter(account_ids)) if len(account_ids) == 1 and not linked.get("paging") else ""
            won = attrs.get("hs_is_closed_won") == "true"
            stamp = row["updatedAt"]
            fields = HUB_DEAL[2:]
        else:
            account, won, stamp = row.get("AccountId"), row.get("IsWon") is True, row["SystemModstamp"]
            fields = SF_DEAL[4:]
        if not isinstance(stamp, str) or not stamp:
            raise ConnectorError("partial", "Provider omitted its record version timestamp.")
        result.append([provider + ":deal:" + key, provider, "deal", key, account, "", stamp, stamp,
                       "won" if won else "other", *[attrs.get(field) for field in fields]])
    return result
