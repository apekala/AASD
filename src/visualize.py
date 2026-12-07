"""Draws the graph. Run from the repo root: `uv run python -m src.visualize`.

Prints ASCII to the terminal and writes `graph.mmd` (Mermaid) and `graph.png`
to the gitignored `out/` folder. The PNG is rendered by the mermaid.ink web
service, so it needs internet access.
"""

from pathlib import Path

from src.graph import build_graph

OUTPUT_DIR = Path("out")


def main() -> None:
    # xray=True expands the knowledge subgraph instead of drawing it as one box.
    graph = build_graph().get_graph(xray=True)
    OUTPUT_DIR.mkdir(exist_ok=True)

    print(graph.draw_ascii())

    mermaid_path = OUTPUT_DIR / "graph.mmd"
    mermaid_path.write_text(graph.draw_mermaid())
    print(f"Saved {mermaid_path}")

    png_path = OUTPUT_DIR / "graph.png"
    png_path.write_bytes(graph.draw_mermaid_png())
    print(f"Saved {png_path}")


if __name__ == "__main__":
    main()
