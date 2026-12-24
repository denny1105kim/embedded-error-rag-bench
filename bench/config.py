"""Fixed settings of the benchmark, shared by the runner and the grader."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (Ollama tag, think flag). All builds are Q4_K_M and identical on both devices.
# think=False runs a model with a reasoning mode in its non-reasoning mode;
# None leaves the field out of the request.
MODELS = [
    ("ministral-3:8b-instruct-2512-q4_K_M", None),
    ("granite4.2:8b-q4_K_M", None),
    ("qwen3:8b", False),
    ("gemma3n:e4b", None),
    ("exaone3.5:7.8b", None),
    ("qwen2.5-coder:7b", None),
    ("qwen3.5:4b", False),
    ("gemma3:4b", None),
    ("qwen3:4b-instruct-2507-q4_K_M", False),
    ("phi4-mini:3.8b", None),
    ("ministral-3:3b-instruct-2512-q4_K_M", None),
    ("granite4:micro-h", None),
    ("qwen2.5-coder:3b", None),
]

CONFIGS = ["none", "dense", "hybrid", "graph", "vecgraph"]

# One generation per question, no sampling variety, bounded output.
GENERATION_OPTIONS = {"temperature": 0.1, "num_ctx": 8192, "seed": 20260902, "num_predict": 600}

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11435"


def stay_offline():
    """The benchmark targets a closed network: never reach out for the embedding model."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def model_tag(model):
    """File-name form of an Ollama tag."""
    return model.replace(":", "_").replace("/", "_")


def configs_for(condition):
    """No-RAG never sees the corpus, so it is run once, in the exclude condition."""
    return CONFIGS if condition == "exclude" else CONFIGS[1:]
