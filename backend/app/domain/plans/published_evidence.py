"""Persist and recheck only the minimal Planner evidence used by product rules."""
from hashlib import sha256
from math import isfinite
from urllib.parse import urlsplit, urlunsplit

from ...agents.planner_agent.contracts import route_evidence_applies
from ...agents.planner_agent.effective_facts import resolve_effective_activity_facts
from ...agents.planner_agent.contracts import OpeningHoursStatus
from ...agents.planner_agent.opening_hours import evaluate_opening_hours
from ...agents.planner_agent.validator import effective_route_buffer
from ..constraints.walking import DayWalking, TransferWalking


def _digest(value):
    return sha256(repr(value).encode('utf8')).hexdigest()


def _data(item):
    return item.planning_evidence if isinstance(item.planning_evidence, dict) else {}


def _number(value):
    try:
        return type(value) in (int, float) and isfinite(value) and value >= 0
    except OverflowError:
        return False


def publication_contract(value):
    """Reject incompatible publication metadata without discarding obligations."""
    if value is None or value == {}:
        return {}, True
    if not isinstance(value, dict):
        return {}, False
    ids = value.get('required_hours_item_ids', [])
    valid = (type(value.get('version')) is int and value['version'] in (1, 2)
             and type(value.get('participant_count')) is int and value['participant_count'] > 0
             and all(k in value for k in ('required_budget', 'opening_hours_required', 'required_hours_item_ids'))
             and all(type(value[k]) is bool for k in ('required_budget', 'opening_hours_required') if k in value)
             and isinstance(ids, list) and all(isinstance(i, str) and i for i in ids))
    return (value, True) if valid else ({}, False)


def cost_bound(cost, currency, side, *, transport=False, estimated=False):
    """Read a normalized, finite bound from retained evidence."""
    if not isinstance(cost, dict):
        return None
    kind = cost.get('kind')
    if kind not in (('estimated',) if estimated else ('exact', 'range')):
        return None
    if not transport and (cost.get('unit') != 'per_person' or cost.get('scope') not in ('activity', 'meal')):
        return None
    if not transport and cost.get('source_unit') not in ('per_person', 'per_group', 'per_visit'):
        return None
    if transport and not cost.get('non_monetary') and (
            cost.get('unit') != 'per_person' or cost.get('scope') != 'ground_transport'
            or cost.get('source_unit') not in ('per_person', 'per_group', 'per_visit')):
        return None
    lower, upper = cost.get('lower'), cost.get('upper')
    if transport and cost.get('non_monetary') and not (
            kind == 'exact' and cost.get('currency') is None and lower == upper == 0):
        return None
    if any(v is not None and not _number(v) for v in (lower, upper)):
        return None
    if kind == 'exact' and (lower is None or upper is None):
        return None
    if side == 'upper' and lower is None:
        return None
    if lower is not None and upper is not None and (lower > upper or kind == 'exact' and lower != upper):
        return None
    value = cost.get(side)
    if cost.get('currency') != currency and not (
            transport and cost.get('non_monetary') is True and cost.get('currency') is None
            and lower == upper == 0):
        return None
    if not _number(value) or (not estimated and cost.get(side + '_reliable') is not True):
        return None
    return value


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
                     'upper_reliable': cost.reliable_upper_bound, 'unit': 'per_person',
                     'scope': cost.scope.value, 'source_unit': cost.unit.value}
    binding = _digest((item_identity(origin, origin_hour), item_identity(destination, destination_hour)))
    return {'origin_id': origin.id, 'destination_id': destination.id, 'mode': leg.mode.value,
            'duration_sec': route.estimated_duration_sec, 'buffer_min': effective_route_buffer(leg, buffers),
            'distance_m': route.route_distance_m,
            'walking_m': route.walking_distance_m, 'walking_complete': route.walking_distance_complete,
            'departure': route.departure_time_iso,
            'source_ref': route.route_evidence_id, 'provider': route.provider, 'revision': revision,
            'cost': cost_data, 'binding': binding,
            'mode_binding': _digest((binding, leg.mode.value, route.route_evidence_id))}


def current_route(origin, destination, origin_hour, destination_hour):
    route = destination.incoming_route or {}
    if not isinstance(route, dict):
        return None
    if not _number(route.get('duration_sec')) or not _number(route.get('buffer_min')):
        return None
    if (route.get('mode') not in ('walk', 'bicycle', 'drive', 'approximated_transit')
            or route.get('walking_m') is not None and not _number(route['walking_m'])):
        return None
    if (route.get('origin_id') != origin.id or route.get('destination_id') != destination.id
            or origin.day_date != destination.day_date or origin_hour is None or destination_hour is None
            or route.get('binding') != _digest((item_identity(origin, origin_hour),
                                               item_identity(destination, destination_hour)))):
        return None
    if ('mode_binding' in route or 'walking_complete' in route) and route.get('mode_binding') != _digest((
            route.get('binding'), route.get('mode'), route.get('source_ref'))):
        return None
    departure = route.get('departure')
    if departure is not None and not isinstance(departure, str):
        return None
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


def walking_facts_by_day(items, projection):
    """Use the current authoritative independent-card pairing and route bindings."""
    by_id = {i.id: i for i in items}
    rows_by_day = {}
    for row in projection.activities:
        if row.activity_card_id in by_id:
            rows_by_day.setdefault(row.day_date, []).append(row)
    result = {}
    for day, rows in rows_by_day.items():
        # The projection's activity lane is authoritative; malformed time
        # order is independently blocked by schedule validation.
        transfers = []
        for a, b in zip(rows, rows[1:]):
            origin, destination = by_id[a.activity_card_id], by_id[b.activity_card_id]
            route = current_route(origin, destination, a.time_value, b.time_value)
            if route is None or origin.duration_min is None:
                transfers.append(TransferWalking.unknown())
            else:
                transfers.append(TransferWalking.from_route(
                    route["mode"], route.get("walking_m"), route.get("walking_complete")))
        result[day] = DayWalking.from_transfers(transfers)
    return result


def verified_cost(item, currency, hour):
    data = _data(item)
    if hour is None or data.get('cost_binding') != cost_identity(item, hour):
        return None
    cost = data.get('cost') if isinstance(data.get('cost'), dict) else {}
    if cost_bound(cost, currency, 'lower') is None:
        return None
    return cost_bound(cost, currency, 'upper')


def current_opening_status(item, hour):
    data = _data(item)
    hours = data.get('opening_hours')
    if hours is None:
        return OpeningHoursStatus.UNKNOWN if data.get('place_id') else None
    if not isinstance(hours, dict):
        return OpeningHoursStatus.UNKNOWN
    if (type(hours.get('required')) is not bool
            or hours.get('schedule') is not None and not isinstance(hours['schedule'], str)):
        return OpeningHoursStatus.UNKNOWN
    if any(hours.get(k) is not None and (not _number(hours[k]) or hours[k] > 24)
           for k in ('opens', 'closes')):
        return OpeningHoursStatus.UNKNOWN
    if data.get('place_id') and 'opening_hours' not in data:
        return OpeningHoursStatus.UNKNOWN
    if data.get('hours_binding') and data['hours_binding'] != hours_identity(item):
        return OpeningHoursStatus.UNKNOWN if hours.get('required') else None
    if not hours.get('required'):
        return None
    if (hours.get('verified') is not True or data.get('hours_binding') != hours_identity(item)
            or hours.get('date') != item.day_date.isoformat()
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
        if upper is not None:
            price = 'verified_exact' if cost.get('kind') == 'exact' else 'verified_range'
        elif cost_bound(cost, currency, 'lower', estimated=True) is not None and cost_bound(cost, currency, 'upper', estimated=True) is not None:
            price = 'estimated'
    price_data = {'state': price, 'currency': currency}
    if price in ('verified_exact', 'estimated', 'verified_range'):
        lower, upper = cost['lower'], cost['upper']
        if lower == upper and price != 'verified_range':
            price_data['amount'] = lower
        else:
            price_data.update(minimum=lower, maximum=upper)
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
            'price': price_data,
            'opening_hours': {'state': hours}, 'incoming_route': incoming}


def published_cost_bounds(items, projection, currency):
    """Sum independently reliable bounds, including every adjacent ground leg."""
    times = {r.activity_card_id: r.time_value for r in projection.activities}
    ordered = sorted(items, key=lambda i: (i.day_date, times.get(i.id) if times.get(i.id) is not None else 99, i.id))
    costs = []
    for i in ordered:
        data = _data(i)
        if times.get(i.id) is None or data.get('cost_binding') != cost_identity(i, times.get(i.id)):
            costs.append({})
        else:
            costs.append(data.get('cost') or {})
    for a, b in zip(ordered, ordered[1:]):
        if a.day_date != b.day_date:
            continue
        route = current_route(a, b, times.get(a.id), times.get(b.id))
        cost = route.get('cost') if route else None
        if isinstance(cost, dict) and cost.get('non_monetary') and route.get('mode') not in ('walk', 'bicycle'):
            cost = None
        costs.append(cost or {})

    def total(name):
        values = [cost_bound(c, currency, name, transport=index >= len(ordered))
                  for index, c in enumerate(costs)]
        if not values or any(v is None for v in values):
            return None
        result = sum(values)
        return round(result, 2) if _number(result) else None

    lower, upper = total('lower'), total('upper')
    exact = (upper if upper is not None and lower == upper and
             all(c.get('kind') == 'exact' for c in costs) else None)
    return lower, upper, exact


def published_costs(items, projection, currency):
    """Return a reliable upper bound and an exact total, or None when incomplete."""
    _, upper, exact = published_cost_bounds(items, projection, currency)
    return upper, exact
