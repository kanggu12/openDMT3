"""CREW CHALLENGE on the players' site: /crews/missions, every set a player finds in the game with what each mission asks
for and earns, what they cleared, and how far their crew is with this week's. CREW RACE is on a crew's page (crew_pages.py).
The API's twin is api_modes.py (GET /api/v1/missions); both show what mode_views.py makes.

routes(site) gives create_app (app.py) the route for the players' site and for the one port that serves everything.
"""

from starlette.routing import Route

from opendmt3.server.web import mode_views as views


def _columns(sets):
    """The sets in two columns, each in turn where less stands already (a set's head and words take about a mission's
    room), with the place each has in all ("order": the one column of a narrow page)."""
    columns, heights = ([], []), [0, 0]
    for order, each in enumerate(sets):
        side = heights.index(min(heights))
        columns[side].append(dict(each, order=order))
        heights[side] += 1.4 + len(each["missions"])
    return columns


def routes(site):
    """The missions' page, for one Site."""

    def missions_page(request):
        user = site.account(request)
        found = views.players_sets(site, user)
        return site.render(request, "missions.html", user=user, found=found, columns=_columns(found["sets"]),
                           **views.songs_there(site))

    return [Route("/crews/missions", missions_page)]
