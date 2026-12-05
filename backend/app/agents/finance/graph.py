from langgraph.graph import END, START, StateGraph

from app.agents.finance.node import finance_node


def build_finance_graph():
    builder = StateGraph(dict)
    builder.add_node("finance", finance_node)
    builder.add_edge(START, "finance")
    builder.add_edge("finance", END)
    return builder.compile()


graph = build_finance_graph()
