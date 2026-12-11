import { useEffect, useMemo, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { itemMapCoords } from './plan-feature/directEditContract.js'

const flattenDays = days => {
  let globalIndex = 0
  return days.flatMap((day, dayIdx) => {
    const parsedDayNum = Number((day.label?.match(/\d+/) || [])[0])
    const dayNumber = Number.isFinite(parsedDayNum) && parsedDayNum > 0 ? parsedDayNum : dayIdx + 1
    const dayToneIndex = (dayNumber - 1) % 4
    return (day.items || []).map((item, index) => ({
      ...item,
      dayLabel: day.label,
      dayDate: day.date,
      dayIndex: dayToneIndex,
      dayTag: String(dayNumber),
      stopNumber: days.length > 1 ? ++globalIndex : index + 1,
    }))
  })
}

const DAY_ROUTE_COLORS = ['#39788D', '#254963', '#A36149', '#526775']

// markerMode 'day': overview by day (D1/D2/D3) with consistent Day Identity color
// markerMode 'stop': single-day view numbered in stop sequence (1/2/3)
const markerIcon = (item, selected, markerMode) => L.divIcon({
  className: `leafletTripMarker day${item.dayIndex % 4}${selected ? ' selected' : ''}${markerMode === 'day' ? ' byDay' : ''}`,
  html: `<span><b>${markerMode === 'day' ? 'D' + item.dayTag : item.stopNumber}</b></span>`,
  iconSize: [34, 34],
  iconAnchor: [17, 17],
})

const curvedRoute = points => {
  if (points.length < 2) return points
  return points.slice(0, -1).flatMap((start, index) => {
    const end = points[index + 1]
    const direction = index % 2 === 0 ? 1 : -1
    const dx = end[1] - start[1]
    const dy = end[0] - start[0]
    const control = [
      (start[0] + end[0]) / 2 - dx * 0.18 * direction,
      (start[1] + end[1]) / 2 + dy * 0.18 * direction,
    ]
    return Array.from({ length: 18 }, (_, step) => {
      const t = step / 18
      const oneMinus = 1 - t
      return [
        oneMinus * oneMinus * start[0] + 2 * oneMinus * t * control[0] + t * t * end[0],
        oneMinus * oneMinus * start[1] + 2 * oneMinus * t * control[1] + t * t * end[1],
      ]
    })
  }).concat([points[points.length - 1]])
}

export default function TripMap({ days, selectedItemId, onSelectItem, compact = false, variant = 'sketch', markerMode = 'stop' }) {
  const mapRef = useRef(null)
  const layerRef = useRef(null)
  const containerRef = useRef(null)
  const invalidateTimerRef = useRef(null)
  const markersByIdRef = useRef(new Map())
  const itemsByIdRef = useRef(new Map())
  const selectedIdRef = useRef(selectedItemId)
  const onSelectItemRef = useRef(onSelectItem)
  onSelectItemRef.current = onSelectItem

  const baseItems = useMemo(() => flattenDays(days), [days])

  const mappedItems = useMemo(() => baseItems.flatMap(item => {
    const coords = itemMapCoords(item)
    return coords ? [{ ...item, coords }] : []
  }), [baseItems])

  const geometryKey = useMemo(
    () => mappedItems.map(item => `${item.id}@${item.coords.join(',')}:${item.dayTag}:${item.stopNumber}:${item.title}`).join('|'),
    [mappedItems],
  )
  const mappedItemsRef = useRef(mappedItems)
  mappedItemsRef.current = mappedItems
  const fittedGeometryRef = useRef('')

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return
    const map = L.map(containerRef.current, {
      zoomControl: !compact,
      attributionControl: true,
      scrollWheelZoom: false,
      dragging: !compact,
      doubleClickZoom: !compact,
      boxZoom: !compact,
      keyboard: !compact,
      tap: !compact,
    })
    map.attributionControl.setPrefix(false)
    if (variant === 'real') {
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        attribution: '&copy; OpenStreetMap contributors',
      }).addTo(map)
    } else {
      map.attributionControl.addAttribution('Geocoding &copy; OpenStreetMap contributors')
    }
    layerRef.current = L.layerGroup().addTo(map)
    mapRef.current = map
    return () => {
      if (invalidateTimerRef.current !== null) window.clearTimeout(invalidateTimerRef.current)
      invalidateTimerRef.current = null
      markersByIdRef.current.clear()
      itemsByIdRef.current.clear()
      layerRef.current?.clearLayers()
      map.remove()
      mapRef.current = null
      layerRef.current = null
      fittedGeometryRef.current = ''
    }
  }, [compact, variant])

  // Rebuild markers and routes only when actual map geometry or markerMode changes,
  // never on simple selection changes or unrelated SSE re-renders.
  useEffect(() => {
    const map = mapRef.current
    const layer = layerRef.current
    if (!map || !layer) return

    if (invalidateTimerRef.current !== null) window.clearTimeout(invalidateTimerRef.current)
    invalidateTimerRef.current = window.setTimeout(() => {
      if (mapRef.current !== map) return
      invalidateTimerRef.current = null
      map.invalidateSize()
    }, 80)
    const invalidateTimer = invalidateTimerRef.current

    layer.clearLayers()
    markersByIdRef.current.clear()
    itemsByIdRef.current.clear()

    const items = mappedItemsRef.current
    if (!items.length) {
      if (fittedGeometryRef.current !== 'empty') {
        fittedGeometryRef.current = 'empty'
        map.setView([41.8781, -87.6298], 12, { animate: false })
      }
      return () => {
        window.clearTimeout(invalidateTimer)
        if (invalidateTimerRef.current === invalidateTimer) invalidateTimerRef.current = null
      }
    }

    const currentSelectedId = selectedIdRef.current
    const points = items.map(item => item.coords)
    items.forEach(item => {
      const isSelected = item.id === currentSelectedId
      const marker = L.marker(item.coords, {
        icon: markerIcon(item, isSelected, markerMode),
        zIndexOffset: isSelected ? 400 : 0,
      })
        .addTo(layer)
        .bindTooltip(markerMode === 'day' ? `Day ${item.dayTag} · ${item.title}` : `${item.stopNumber}. ${item.title}`, {
          className: 'handDrawnMapLabel',
          direction: 'top',
          offset: [0, -18],
          permanent: compact,
        })
        .on('click', () => onSelectItemRef.current?.(item.id))
      markersByIdRef.current.set(item.id, marker)
      itemsByIdRef.current.set(item.id, item)
    })

    if (points.length > 1) {
      const routeColor = markerMode === 'stop'
        ? DAY_ROUTE_COLORS[items[0].dayIndex % 4]
        : '#254963'
      L.polyline(curvedRoute(points), {
        className: 'handDrawnRouteLine',
        color: routeColor,
        weight: compact ? 2 : 3,
        opacity: variant === 'real' ? 0.78 : 0.62,
        dashArray: variant === 'real' ? '6 8' : '8 10',
        lineCap: 'round',
        lineJoin: 'round',
      }).addTo(layer)
    }

    const boundsKey = items.map(item => `${item.id}@${item.coords.join(',')}`).join('|')
    if (boundsKey !== fittedGeometryRef.current) {
      fittedGeometryRef.current = boundsKey
      const bounds = L.latLngBounds(points)
      map.fitBounds(bounds, { padding: compact ? [20, 20] : [34, 34], maxZoom: compact ? 14 : 13, animate: false })
    }

    return () => {
      window.clearTimeout(invalidateTimer)
      if (invalidateTimerRef.current === invalidateTimer) invalidateTimerRef.current = null
    }
  }, [compact, geometryKey, markerMode, variant])

  // Update marker selection halo in-place without clearing layers or refitting bounds.
  useEffect(() => {
    const previousId = selectedIdRef.current
    selectedIdRef.current = selectedItemId
    const markers = markersByIdRef.current
    const items = itemsByIdRef.current
    if (previousId && previousId !== selectedItemId) {
      const prevMarker = markers.get(previousId)
      const prevItem = items.get(previousId)
      if (prevMarker && prevItem) {
        prevMarker.setIcon(markerIcon(prevItem, false, markerMode))
        prevMarker.setZIndexOffset(0)
      }
    }
    if (selectedItemId) {
      const nextMarker = markers.get(selectedItemId)
      const nextItem = items.get(selectedItemId)
      if (nextMarker && nextItem) {
        nextMarker.setIcon(markerIcon(nextItem, true, markerMode))
        nextMarker.setZIndexOffset(400)
      }
    }
  }, [markerMode, selectedItemId])

  return <div className={cx('tripLeafletMap', variant === 'real' ? 'realMap' : 'handDrawn', compact && 'compact')} ref={containerRef}/>
}

const cx = (...classes) => classes.filter(Boolean).join(' ')
