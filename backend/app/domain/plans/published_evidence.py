"""Persist and recheck only the minimal Planner evidence used by product rules."""
from hashlib import sha256
from math import isfinite
from urllib.parse import urlsplit, urlunsplit

from ...agents.planner_agent.contracts import route_evidence_applies
from ...agents.planner_agent.effective_facts import resolve_effective_activity_facts
from ...agents.planner_agent.contracts import OpeningHoursStatus
from ...agents.planner_agent.opening_hours import evaluate_opening_hours
from ...agents.planner_agent.validator import effective_route_buffer


def _digest(value):
    return sha256(repr(value).encode('utf8')).hexdigest()


def _data(item):
    return item.planning_evidence if isinstance(item.planning_evidence, dict) else {}


def _reference(value):
    if not value:
        return None
    p = urlsplit(value)
    return (urlunsplit((p.scheme, p.hostname or '', p.path, '', '')) if p.scheme in {'http', 'https'}
            else str(value)[:200])


def item_identity(item, hour):
    data = _data(item)
    number = lambda x: float(x) if x is not None else None
    return (item.id, item.day_date.isoformat(), number(hour), item.duration_min, item.place,
            number(item.lat), number(item.lng), data.get('place_id'))


def cost_identity(item, hour):
    return _digest((item.id, item.day_date.isoformat(), item.duration_min, item.title, item.place,
        *(float(x) if x is not None else None for x in
          (hour, item.lat, item.lng, item.price_per_person))))


def hours_identity(item):
    return _digest((item.id, item.day_date.isoformat(), item.title, item.place,
                    float(item.lat) if item.lat is not None else None,
                    float(item.lng) if item.lng is not None else None,
                    _data(item).get('place_id')))


def activity_evidence(item, activity, place, effective, *, hours_required=False):
    cost = effective.cost
    from ...agents.planner_agent.duration_resolution import resolve_duration
    source = getattr(activity, 'duration_source', None)
    resolution = resolve_duration(place)
    if source is None and resolution and resolution.minutes == item.duration_min:
        source = resolution.source
    data = {'place_id': place.place_id, 'place_namespace': place.provenance.source_ref.split(':', 1)[0] if ':' in place.provenance.source_ref else place.provenance.source.value,
            'local_name': place.local_name, 'duration_source': (
                source if source in
                ('model_estimate', 'category_estimate', 'place_fact', 'user_provided') else None),
            'source_ref': _reference(place.provenance.source_ref), 'fact_refs': list(effective.active_evidence_ids),
            'opening_hours': {'required': bool(hours_required or effective.opening_hours_verified),
                'date': item.day_date.isoformat(), 'schedule': effective.opening_hours_schedule,
                'opens': effective.opens_hour, 'closes': effective.closes_hour,
                'verified': effective.opening_hours_verified},
            'cost': {'kind': cost.kind.value, 'lower': cost.min_amount, 'upper': cost.max_amount,
                     'currency': cost.currency, 'unit': 'per_person', 'scope': cost.scope.value,
                     'lower_reliable': cost.reliable_lower_bound, 'upper_reliable': cost.reliable_upper_bound,
                     'source_unit': cost.unit.value, 'evidence_ref': cost.evidence_id}}
    item.planning_evidence = data
    data['cost_binding'] = cost_identity(item, item.start_hour)
    data['hours_binding'] = hours_identity(item)
    data['duration_binding'] = _digest((hours_identity(item), item.duration_min,
                                        float(item.start_hour) if item.start_hour is not None else None))
    data['price_state'] = ('verified' if cost.kind.value in ('exact', 'range') and cost.reliable_upper_bound
                           else 'estimated' if cost.kind.value == 'estimated' else 'unverified')
    data['hours_state'] = 'verified' if effective.opening_hours_verified else 'unverified'
    item.planning_evidence = dict(data)


def route_record(origin, destination, origin_hour, destination_hour, leg, route, revision, buffers=None):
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
        cost_data = {'kind': 'exact', 'lower': 0, 'upper': 0, 'currency': None, 'non_monetary': True,
                     'lower_reliable': True, 'upper_reliable': True}
    elif cost is None:
        cost_data = {'kind': 'unknown', 'upper_reliable': False}
    else:
        cost_data = {'kind': cost.kind.value, 'lower': cost.min_amount, 'upper': cost.max_amount,
                     'currency': cost.currency, 'lower_reliable': cost.reliable_lower_bound,
                     'upper_reliable': cost.reliable_upper_bound}
    return {'origin_id': origin.id, 'destination_id': destination.id, 'mode': leg.mode.value,
            'duration_sec': route.estimated_duration_sec, 'buffer_min': effective_route_buffer(leg, buffers),
            'distance_m': route.route_distance_m,
            'walking_m': route.walking_distance_m, 'departure': route.departure_time_iso,
            'source_ref': route.route_evidence_id, 'provider': route.provider, 'revision': revision,
            'cost': cost_data, 'binding': _digest((item_identity(origin, origin_hour),
                                                  item_identity(destination, destination_hour)))}


def current_route(origin, destination, origin_hour, destination_hour):
    route = destination.incoming_route or {}
    if not isinstance(route, dict):
        return None
    if (not isinstance(route.get('duration_sec'), (int, float)) or
            not isfinite(route['duration_sec']) or route['duration_sec'] < 0 or
            not isinstance(route.get('buffer_min'), (int, float)) or route['buffer_min'] < 0):
        return None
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
    data = _data(item)
    if hour is None or data.get('cost_binding') != cost_identity(item, hour):
        return None
    cost = data.get('cost') if isinstance(data.get('cost'), dict) else {}
    upper = cost.get('upper')
    if (cost.get('kind') not in ('exact', 'range') or cost.get('currency') != currency
            or not cost.get('upper_reliable') or
            not isinstance(upper, (int, float)) or not isfinite(upper) or upper < 0):
        return None
    return upper


def current_opening_status(item, hour):
    data = _data(item)
    hours = data.get('opening_hours') or {}
    if not isinstance(hours, dict):
        return OpeningHoursStatus.UNKNOWN
    if data.get('place_id') and 'opening_hours' not in data:
        return OpeningHoursStatus.UNKNOWN
    if data.get('hours_binding') and data['hours_binding'] != hours_identity(item):
        return OpeningHoursStatus.UNKNOWN if hours.get('required') else None
    if not hours.get('required'):
        return None
    if (not hours.get('verified') or hours.get('date') != item.day_date.isoformat()
            or hour is None or item.duration_min is None or item.duration_min <= 0):
        return OpeningHoursStatus.UNKNOWN
    try:
        return evaluate_opening_hours(schedule_expr=hours.get('schedule'), day_date=item.day_date,
            start_hour=hour, end_hour=hour + item.duration_min / 60,
            opens_hour_fallback=hours.get('opens'), closes_hour_fallback=hours.get('closes')).status
    except (TypeError, ValueError, OverflowError):
        return OpeningHoursStatus.UNKNOWN


def activity_projection(item, hour, currency, previous=None, previous_hour=None):
    """Project only evidence still bound to the current independent cards."""
    data = _data(item)
    source = data.get('duration_source')
    if (source not in ('user_provided', 'place_fact', 'model_estimate', 'category_estimate')
            or hour is None or data.get('duration_binding') != _digest((hours_identity(item), item.duration_min, float(hour)))):
        source = 'unknown'
    cost = data.get('cost') if isinstance(data.get('cost'), dict) else {}
    price = 'unverified'
    if hour is not None and data.get('cost_binding') == cost_identity(item, hour) and cost.get('currency') == currency:
        upper = verified_cost(item, currency, hour)
        if (upper is not None and cost.get('lower_reliable') and isinstance(cost.get('lower'), (int, float))
                and isfinite(cost['lower']) and 0 <= cost['lower'] <= upper
                and (cost.get('kind') != 'exact' or cost['lower'] == upper)):
            price = 'verified_exact' if cost.get('kind') == 'exact' else 'verified_range'
        elif cost.get('kind') == 'estimated':
            price = 'estimated'
    hours = 'unverified'
    if (hour is not None and isinstance(data.get('opening_hours'), dict)
            and data.get('hours_binding') == hours_identity(item)):
        status = current_opening_status(item, hour)
        if status == OpeningHoursStatus.OPEN:
            hours = 'verified_open'
        elif status == OpeningHoursStatus.CLOSED:
            hours = 'verified_closed'
    incoming = {'state': 'none'}
    if previous is not None:
        route = current_route(previous, item, previous_hour, hour)
        incoming = {'state': 'invalidated' if item.incoming_route else 'unverified'}
        if (route and route.get('mode') in ('walk', 'bicycle', 'drive', 'approximated_transit')
                and isinstance(route.get('duration_sec'), (int, float))
                and isfinite(route['duration_sec']) and route['duration_sec'] >= 0):
            incoming = {'state': 'verified', 'mode': route['mode'],
                        'duration_minutes': route['duration_sec'] / 60}
    return {'duration': {'minutes': item.duration_min, 'source': source},
            'price': {'state': price, 'currency': currency},
            'opening_hours': {'state': hours}, 'incoming_route': incoming}


def published_cost_bounds(items, projection, currency):
    """Sum independently reliable bounds, including every adjacent ground leg."""
    times = {r.activity_card_id: r.time_value for r in projection.activities}
    ordered = sorted(items, key=lambda i: (i.day_date, times.get(i.id) if times.get(i.id) is not None else 99, i.id))
    costs = []
    for i in ordered:
        data = i.planning_evidence or {}
        if times.get(i.id) is None or data.get('cost_binding') != cost_identity(i, times.get(i.id)):
            costs.append({})
        else:
            costs.append(data.get('cost') or {})
    for a, b in zip(ordered, ordered[1:]):
        if a.day_date != b.day_date:
            continue
        route = current_route(a, b, times.get(a.id), times.get(b.id))
        costs.append((route.get('cost') or {}) if route else {})

    def bound(cost, name):
        value = cost.get(name)
        if (cost.get('kind') not in ('exact', 'range') or not cost.get(name + '_reliable')
                or cost.get('currency') != currency and not (
                    cost.get('non_monetary') is True and cost.get('currency') is None and value == 0)
                or not isinstance(value, (int, float)) or not isfinite(value) or value < 0):
            return None
        return value

    def total(name):
        values = [bound(c, name) for c in costs]
        return round(sum(values), 2) if values and all(v is not None for v in values) else None

    lower, upper = total('lower'), total('upper')
    exact = (upper if upper is not None and lower == upper and
             all(c.get('kind') == 'exact' for c in costs) else None)
    return lower, upper, exact


def published_costs(items, projection, currency):
    """Return a reliable upper bound and an exact total, or None when incomplete."""
    _, upper, exact = published_cost_bounds(items, projection, currency)
    return upper, exact
