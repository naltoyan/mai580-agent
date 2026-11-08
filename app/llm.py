import os
#os.environ["NO_PROXY"] = "localhost,127.0.0.1"

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

load_dotenv()

model = init_chat_model(
    os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
    model_provider="openai",
    temperature=0,
)

# model = init_chat_model(
#     "mistral-8k",
#     model_provider="openai",
#     base_url="http://localhost:11434/v1/",
#     api_key="ollama", # required by the client but ignored by Ollama
#     temperature=0,
# )
