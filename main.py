from fastapi import FastAPI

app = FastAPI(title="Світлочас", version="0.1.0", docs_url="/light/docs",
              openapi_url="/light/openapi.json", redoc_url=None,
              swagger_ui_oauth2_redirect_url=None)
