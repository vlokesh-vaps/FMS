import warnings

try:
    from langchain_core._api import LangChainPendingDeprecationWarning

    warnings.filterwarnings("ignore", category=LangChainPendingDeprecationWarning)
except Exception:
    pass
warnings.filterwarnings("ignore", message=r".*allowed_objects.*")
