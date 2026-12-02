"""Playoff tracker: the three division leaders get in, then the next three
non-leaders by total points scored ("wild cards").

Points and the last-3-week average are summed from completed weekly
scoreboards, so an in-progress week never moves the table mid-Sunday.
Completed weeks never change, so they're cached for the life of the process;
standings (which decide division leaders) are cached briefly.
"""
import time

WILD_CARDS = 3
RECENT_WEEKS = 3
STANDINGS_TTL_SECONDS = 300

# Yahoo nicknames that don't match the names the league uses.
MANAGER_NAMES = {'Daniel': 'Dan', 'Patrick': 'Pat'}

_week_cache = {}  # week -> {team_id: points}, completed weeks only
_standings_cache = {'at': 0.0, 'data': None}


def _text(value):
    return value.decode('utf-8') if isinstance(value, bytes) else str(value)


def _manager_name(team):
    nickname = _text(team.managers[0].nickname) if team.managers else _text(team.name)
    first = nickname.split()[0]
    return MANAGER_NAMES.get(first, first)


def _standings(query):
    now = time.time()
    if _standings_cache['data'] is None or now - _standings_cache['at'] > STANDINGS_TTL_SECONDS:
        settings = query.get_league_settings()
        divisions = {d.division_id: _text(d.name) for d in (settings.divisions or [])}
        metadata = query.get_league_metadata()
        teams = query.get_league_standings().teams
        _standings_cache['data'] = (divisions, metadata.current_week, settings.playoff_start_week, teams)
        _standings_cache['at'] = now
    return _standings_cache['data']


def _week_points(query, week):
    """{team_id: points} for a completed week, or None if it isn't final yet."""
    if week in _week_cache:
        return _week_cache[week]
    scoreboard = query.get_league_scoreboard_by_week(week)
    if any(m.status != 'postevent' for m in scoreboard.matchups):
        return None
    points = {
        team.team_id: float(team.team_points.total)
        for matchup in scoreboard.matchups
        for team in matchup.teams
    }
    _week_cache[week] = points
    return points


def playoff_tracker(query):
    divisions, current_week, playoff_start, teams = _standings(query)
    last_regular_week = playoff_start - 1

    weeks = []
    for week in range(1, min(current_week, last_regular_week) + 1):
        points = _week_points(query, week)
        if points is None:
            break
        weeks.append(points)

    rows = []
    for team in teams:
        scores = [w.get(team.team_id, 0.0) for w in weeks]
        recent = scores[-RECENT_WEEKS:]
        totals = team.team_standings.outcome_totals
        rows.append({
            'team_id': team.team_id,
            'manager': _manager_name(team),
            'team_name': _text(team.name),
            'division_id': team.division_id,
            'division': divisions.get(team.division_id, ''),
            'yahoo_rank': int(team.team_standings.rank),
            'record': f'{totals.wins}-{totals.losses}' + (f'-{totals.ties}' if totals.ties else ''),
            'points': sum(scores),
            'recent_average': sum(recent) / len(recent) if recent else 0.0,
        })

    # Yahoo's standings rank applies the league's tiebreakers, so the best-ranked
    # team in each division is its leader.
    leaders = {}
    for row in sorted(rows, key=lambda r: r['yahoo_rank']):
        leaders.setdefault(row['division_id'], row['team_id'])
    for row in rows:
        row['division_leader'] = row['team_id'] in leaders.values()

    division_leaders = sorted((r for r in rows if r['division_leader']), key=lambda r: r['yahoo_rank'])
    wild_card_race = sorted((r for r in rows if not r['division_leader']), key=lambda r: r['points'], reverse=True)
    cut_line = wild_card_race[WILD_CARDS - 1]['points'] if len(wild_card_race) >= WILD_CARDS else 0.0
    for rank, row in enumerate(wild_card_race, start=1):
        row['rank'] = rank
        row['wild_card'] = rank <= WILD_CARDS
        row['behind_last_wild_card'] = row['points'] - cut_line

    return {
        'division_leaders': division_leaders,
        'wild_card_race': wild_card_race,
        'through_week': len(weeks),
        'last_regular_week': last_regular_week,
        'recent_weeks': min(RECENT_WEEKS, len(weeks)),
    }
