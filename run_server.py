import sys
import uvicorn
from app.core.logging import logger

if __name__ == "__main__":
    logger.info("Starting Autonomous Network Operations & Self-Healing System...")
    logger.info("Dashboard URL: http://127.0.0.1:8000/")
    logger.info("API Docs:      http://127.0.0.1:8000/docs")
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)

