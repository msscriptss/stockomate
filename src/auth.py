import requests
import re
import onetimepass as otp
from urllib.parse import urlparse, parse_qs
from kiteconnect import KiteConnect
import logging

logger = logging.getLogger(__name__)

def perform_zerodha_login(api_key: str, user_id: str, password: str, totp_secret: str) -> str:
    """
    Performs automated login to Zerodha to get the Request Token.
    """
    try:
        kite = KiteConnect(api_key=api_key)
        session = requests.Session()
        
        # 1. Login Page
        logger.info("Initiating login flow...")
        login_url = kite.login_url()
        session.get(login_url)

        # 2. Login POST
        login_payload = {
            "user_id": user_id,
            "password": password,
        }
        logger.info(f"Authenticating user {user_id}...")
        login_response = session.post("https://kite.zerodha.com/api/login", data=login_payload)
        
        if login_response.status_code != 200:
            raise Exception(f"Login failed: {login_response.text}")

        login_data = login_response.json()
        if login_data.get('status') == 'error':
             raise Exception(f"Login error: {login_data.get('message')}")

        request_id = login_data["data"]["request_id"]

        # 3. TOTP POST
        logger.info("Generating TOTP...")
        totp_code = otp.get_totp(totp_secret)
        
        totp_payload = {
            "user_id": user_id,
            "request_id": request_id,
            "twofa_value": totp_code,
            "twofa_type": "totp",
            "skip_session": "true", # Passed as string in some versions, simpler to mimic browser
        }
        
        # Adjust skip_session boolean vs string if needed, based on snippet it uses boolean True
        # But requests handles bools differently sometimes. Snippet used `True`.
        totp_payload["skip_session"] = True

        logger.info("Verifying 2FA...")
        totp_response = session.post("https://kite.zerodha.com/api/twofa", data=totp_payload)

        if totp_response.status_code != 200:
             raise Exception(f"2FA failed: {totp_response.text}")
        
        # 4. Redirect to get Request Token
        # The snippet does `session.get(kite.login_url())` again which redirects to the callback with request_token
        logger.info("Fetching request token...")
        final_response = session.get(login_url, allow_redirects=True)
        
        # Extract from URL
        parsed = urlparse(final_response.url)
        query_params = parse_qs(parsed.query)
        
        if "request_token" in query_params:
            return query_params["request_token"][0]
        
        # Fallback if redirect didn't happen as expected but some error message contains it? 
        # (Snippet logic: regex on e.__str__ looks weird, implies exception on redirect loop or something)
        # We will assume success path first.
        
        raise Exception("Request Token not found in redirect URL. Ensure the redirect URL is set correctly in Zerodha App settings.")

    except Exception as e:
        logger.error(f"Automated login failed: {e}")
        raise e
