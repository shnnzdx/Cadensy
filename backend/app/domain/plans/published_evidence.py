"""Persist and recheck only the minimal Planner evidence used by product rules."""
from hashlib import sha256
from math import isfinite
from urllib.parse import urlsplit, urlunsplit

from ...agents.planner_agent.contracts import route_evidence_applies
from ...agents.planner_agent.effective_facts import resolve_effective_activity_facts


def _digest(value):
    return sha256(repr(value).encode('utf8')).hexdigest()


def _reference(value):
    if not value:
        return None
    p = urlsplit(value)
    return (urlunsplit((p.scheme, p.hostname or '', p.path, '', '')) if p.scheme in {'http', 'https'}
            else str(value)[:200])


def item_identity(item, hour):
    data = item.planning_evidence or {}
    number = lambda x: float(x) if x is not None else None
    return (item.id, item.day_date.isoformat(), number(hour), item.duration_min, item.place,
            number(item.lat), number(item.lng), data.get('place_id'))


def cost_identity(item, hour):
    return _digest((item.id, item.day_date.isoformat(), item.duration_min, item.title, item.place,
        *(float(x) if x is not None else None for x in
          (hour, item.lat, item.lng, item.price_per_person))))


def activity_evidence(item, activity, place, effective):
    cost = effective.cost
    data = {'place_id': place.place_id, 'place_namespace': place.provenance.source_ref.split(':', 1)[0] if ':' in place.provenance.source_ref else place.provenance.source.value,
            'local_name': place.local_name,
            'source_ref': _reference(place.provenance.source_ref), 'fact_refs': list(effective.active_evidence_ids),
            'cost': {'kind': cost.kind.value, 'lower': cost.min_amount, 'upper': cost.max_amount,
                     'currency': cost.currency, 'unit': 'per_person', 'scope': cost.scope.value,
                     'lower_reliable': cost.reliable_lower_bound, 'upper_reliable': cost.reliable_upper_bound,
                     'source_unit': cost.unit.value, 'evidence_ref': cost.evidence_id}}
    item.planning_evidence = data
    data['cost_binding'] = cost_identity(item, item.start_hour)
    item.planning_evidence = dict(data)


def route_record(origin, destination, origin_hour, destination_hour, leg, route, revision):
    if (not route or not route_evidence_applies(route, day_date=origin.day_date,
            departure_hour=origin_hour + (origin.duration_min or 0) / 60)
            or route.origin_place_id != leg.origin_place_id or route.destination_place_id != leg.destination_place_id
            or route.mode != leg.mode or origin.day_date != destination.day_date):
        return None
    for item, lat, lng in ((origin, route.origin_lat, route.origin_lon),
                           (destination, route.destination_lat, route.destination_lon)):
        if (item.lat is None or item.lng is None or not all(isfinite(v) for v in (lat, lng, item.lat, item.lng))
                or abs(item.lat - lat) > 1e-6 or abs(item.lng - lng) > 1e-6):
            return None
    cost = leg.estimated_cost
    if cost is None and leg.mode.value in {'walk', 'bicycle'}:
        cost_data = {'kind': 'exact', 'lower': 0, 'upper': 0, 'currency': None, 'upper_reliable': True}
    elif cost is None:
        cost_data = {'kind': 'unknown', 'upper_reliable': False}
    else:
        cost_data = {'kind': cost.kind.value, 'lower': cost.min_amount, 'upper': cost.max_amount,
                     'currency': cost.currency, 'upper_reliable': cost.reliable_upper_bound}
    return {'origin_id': origin.id, 'destination_id': destination.id, 'mode': leg.mode.value,
            'duration_sec': route.estimated_duration_sec, 'buffer_min': leg.buffer_min or 0,
            'distance_m': route.route_distance_m,
            'walking_m': route.walking_distance_m, 'departure': route.departure_time_iso,
            'source_ref': route.route_evidence_id, 'provider': route.provider, 'revision': revision,
            'cost': cost_data, 'binding': _digest((item_identity(origin, origin_hour),
                                                  item_identity(destination, destination_hour)))}


def current_route(origin, destination, origin_hour, destination_hour):
    route = destination.incoming_route or {}
    if (route.get('origin_id') != origin.id or route.get('destination_id') != destination.id
            or origin.day_date != destination.day_date or origin_hour is None or destination_hour is None
            or route.get('binding') != _digest((item_identity(origin, origin_hour),
                                               item_identity(destination, destination_hour)))):
        return None
    departure = route.get('departure')
    if departure:
        from datetime import datetime
        try:
            dt = datetime.fromisoformat(departure.replace('Z', '+00:00'))
            hour = dt.hour + dt.minute / 60 + dt.second / 3600
            if dt.tzinfo or dt.date() != origin.day_date or abs(hour - origin_hour - (origin.duration_min or 0)/60) > .250001:
                return None
        except (ValueError, TypeError):
            return None
    return route


def verified_cost(item, currency, hour):
    data = item.planning_evidence or {}
    if hour is None or data.get('cost_binding') != cost_identity(item, hour):
        return None
    cost = data.get('cost') or {}
    upper = cost.get('upper')
    if (cost.get('kind') not in ('exact', 'range') or cost.get('currency') != currency
            or not cost.get('upper_reliable') or
            not isinstance(upper, (int, float)) or not isfinite(upper) or upper < 0):
        return None
    return upper


def published_costs(items, projection, currency):
    """Return a reliable upper bound and an exact total, or None when incomplete."""
    times = {r.activity_card_id: r.time_value for r in projection.activities}
    ordered = sorted(items, key=lambda i: (i.day_date, times.get(i.id) if times.get(i.id) is not None else 99, i.id))
    total, exact = 0.0, True
    for i in ordered:
        value = verified_cost(i, currency, times.get(i.id))
        if value is None:
            return None, None
        total += value
        exact &= (i.planning_evidence or {}).get('cost', {}).get('kind') == 'exact'
    for a, b in zip(ordered, ordered[1:]):
        if a.day_date != b.day_date:
            continue
        route = current_route(a, b, times.get(a.id), times.get(b.id))
        if not route:
            return None, None
        cost = route.get('cost') or {}
        value = cost.get('upper')
        if (cost.get('kind') not in ('exact', 'range') or not cost.get('upper_reliable')
                or cost.get('currency') not in (None, currency)
                or not isinstance(value, (int, float)) or not isfinite(value) or value < 0):
            return None, None
        total += value
        exact &= cost.get('kind') == 'exact'
    return round(total, 2), round(total, 2) if exact else None
