import re
from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.core.config import Settings
from app.documents.answers import AnswerServiceUnavailable, answer_question
from app.documents.repository import DocumentRepository
from app.schemas.answer import AnswerResponse
from app.schemas.document import MAX_QUERY_LENGTH, DocumentSearch, SearchHit


class AnswerState(TypedDict):
    question: str
    response: AnswerResponse
    hits: NotRequired[list[SearchHit]]


@dataclass(frozen=True)
class AnswerContext:
    store: DocumentRepository
    settings: Settings


def retrieve(state: AnswerState, runtime: Runtime[AnswerContext]) -> dict[str, list[SearchHit]]:
    request = DocumentSearch(query=state["question"], mode="hybrid")
    return {"hits": runtime.context.store.search(request)}


def broaden_search(
    state: AnswerState, runtime: Runtime[AnswerContext]
) -> dict[str, list[SearchHit]]:
    # PostgreSQL's web search syntax joins plain text with AND. Try individual terms with OR.
    terms = list(dict.fromkeys(re.findall(r"[^\W_]+", state["question"].lower())))[:12]
    if len(terms) < 2:
        return {"hits": []}
    query = " OR ".join(f'"{term}"' for term in terms)
    if len(query) > MAX_QUERY_LENGTH:
        return {"hits": []}
    return {"hits": runtime.context.store.search(DocumentSearch(query=query, mode="keyword"))}


def generate(state: AnswerState, runtime: Runtime[AnswerContext]) -> dict[str, AnswerResponse]:
    settings = runtime.context.settings
    return {
        "response": answer_question(
            state["question"],
            state["hits"],
            api_key=settings.openai_api_key.get_secret_value(),
            model=settings.openai_answer_model,
        )
    }


def after_retrieval(state: AnswerState) -> Literal["generate", "broaden_search"]:
    return "generate" if state["hits"] else "broaden_search"


def after_broadened_search(state: AnswerState) -> Literal["generate", "__end__"]:
    return "generate" if state["hits"] else END


builder = StateGraph(AnswerState, context_schema=AnswerContext)
builder.add_node("retrieve", retrieve)
builder.add_node("broaden_search", broaden_search)
builder.add_node("generate", generate)
builder.add_edge(START, "retrieve")
builder.add_conditional_edges("retrieve", after_retrieval)
builder.add_conditional_edges("broaden_search", after_broadened_search)
builder.add_edge("generate", END)
answer_graph = builder.compile()


def run_answer_workflow(
    question: str, store: DocumentRepository, settings: Settings
) -> AnswerResponse:
    if not settings.openai_api_key.get_secret_value():
        raise AnswerServiceUnavailable("Answer generation is not configured")
    result = answer_graph.invoke(
        {"question": question, "response": AnswerResponse()},
        context=AnswerContext(store=store, settings=settings),
    )
    return result["response"]
