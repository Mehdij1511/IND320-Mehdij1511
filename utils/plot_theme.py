NMBU_DARK_GREEN = "#025C4F"
NMBU_GREEN = "#008571"
NMBU_LIGHT_GREEN = "#DBF8F4"
NMBU_BURGUNDY = "#53143A"
NMBU_BLUE = "#5967A6"

NMBU_CHART_COLORS = [
    NMBU_DARK_GREEN,
    NMBU_BURGUNDY,
    NMBU_BLUE,
    "#5BBEAF",
    "#FFD757",
    "#DB003A",
]


def style_nmbu_figure(figure, *, height=500):
    figure.update_layout(
        height=height,
        font={"family": "Arial, sans-serif", "color": NMBU_DARK_GREEN},
        title={"font": {"family": "Arial, sans-serif", "color": NMBU_DARK_GREEN}},
        paper_bgcolor="#FFFFFF",
        plot_bgcolor=NMBU_LIGHT_GREEN,
        colorway=NMBU_CHART_COLORS,
        margin={"l": 30, "r": 30, "t": 70, "b": 30},
        hoverlabel={
            "bgcolor": "#FFFFFF",
            "bordercolor": NMBU_GREEN,
            "font": {"color": NMBU_DARK_GREEN},
        },
    )

    for index, trace in enumerate(figure.data):
        color = NMBU_CHART_COLORS[index % len(NMBU_CHART_COLORS)]
        if trace.type in {"bar", "scatter"}:
            trace.update(marker={"color": color})
        if trace.type == "scatter":
            trace.update(line={"color": color})
        if trace.type == "pie":
            trace.update(marker={"colors": NMBU_CHART_COLORS})

    return figure
