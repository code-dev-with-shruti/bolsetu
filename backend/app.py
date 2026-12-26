"""Start BolSetu from the main folder: python backend/app.py"""
import uvicorn

from bolsetu import config

if __name__ == "__main__":
    if config.MODE == "live":
        if not config.SARVAM_API_KEY:
            raise SystemExit("Add your Sarvam key first: copy .env.example to .env and fill in SARVAM_API_KEY.")
        print(f"Live mode. Sarvam calls stop after {config.DAILY_CREDIT_LIMIT:g} credits a day.")
    else:
        print("Practice mode. Type instead of speaking. No Sarvam credits are used.")
    print(f"Records are saved in {config.DATABASE_NAME}.")
    print(f"BolSetu is running. Open http://localhost:{config.PORT} in Chrome.")
    uvicorn.run("bolsetu.api:app", host=config.HOST, port=config.PORT)
