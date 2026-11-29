import { useEffect, useState, type KeyboardEvent } from "react"
import type { Map as LeafletMap } from "leaflet"
import { MapContainer, Marker, TileLayer, useMapEvents } from "react-leaflet"
import { LocateFixed, Search } from "lucide-react"
import "leaflet/dist/leaflet.css"
import "@/components/map/bin-map.css"
import { getBinIcon } from "@/components/map/bin-marker-icon"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { config } from "@/lib/config"

export type LatLng = { lat: number; lng: number }

type LocationPickerProps = {
  value: LatLng | null
  onChange: (value: LatLng) => void
}

type SearchResult = { place_id: number; display_name: string; lat: string; lon: string }

const SEARCH_AREA = 0.25

function ClickToPlace({ onChange }: Pick<LocationPickerProps, "onChange">) {
  useMapEvents({
    click: (event) => onChange({ lat: event.latlng.lat, lng: event.latlng.lng }),
  })
  return null
}

export function LocationPicker({ value, onChange }: LocationPickerProps) {
  const [map, setMap] = useState<LeafletMap | null>(null)
  const [initialCenter] = useState<[number, number]>(() =>
    value ? [value.lat, value.lng] : config.mapCenter,
  )
  const [query, setQuery] = useState("")
  const [results, setResults] = useState<SearchResult[]>([])
  const [searching, setSearching] = useState(false)
  const [locating, setLocating] = useState(false)
  const [message, setMessage] = useState("")

  useEffect(() => {
    if (!map) return
    const observer = new ResizeObserver(() => map.invalidateSize())
    observer.observe(map.getContainer())
    return () => observer.disconnect()
  }, [map])

  const placePin = (point: LatLng) => {
    onChange(point)
    map?.flyTo([point.lat, point.lng], 17)
  }

  const search = async () => {
    const text = query.trim()
    if (!text || searching) return
    setSearching(true)
    setMessage("")
    setResults([])
    const [lat, lng] = config.mapCenter
    const params = new URLSearchParams({
      q: text,
      format: "json",
      limit: "5",
      countrycodes: "gh",
      viewbox: `${lng - SEARCH_AREA},${lat + SEARCH_AREA},${lng + SEARCH_AREA},${lat - SEARCH_AREA}`,
      bounded: "1",
    })
    try {
      const response = await fetch(`${config.geocodeUrl}?${params}`)
      if (!response.ok) throw new Error()
      const data = (await response.json()) as SearchResult[]
      setResults(data)
      if (data.length === 0) setMessage("No places found. Try another name, or click the map.")
    } catch {
      setMessage("Search is not available right now. Click the map instead.")
    } finally {
      setSearching(false)
    }
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      event.preventDefault()
      search()
    }
  }

  const pickResult = (result: SearchResult) => {
    placePin({ lat: Number(result.lat), lng: Number(result.lon) })
    setResults([])
    setQuery(result.display_name)
  }

  const useMyLocation = () => {
    if (!navigator.geolocation) {
      setMessage("Your browser cannot share its location.")
      return
    }
    setLocating(true)
    setMessage("")
    navigator.geolocation.getCurrentPosition(
      (position) => {
        placePin({ lat: position.coords.latitude, lng: position.coords.longitude })
        setLocating(false)
      },
      () => {
        setMessage("Could not get your location. Check the browser's location permission.")
        setLocating(false)
      },
      { enableHighAccuracy: true, timeout: 10000 },
    )
  }

  return (
    <div className="space-y-1.5">
      <div className="flex gap-2">
        <Input
          type="search"
          placeholder="Search a place, e.g. Kejetia Market"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={handleKeyDown}
        />
        <Button type="button" variant="outline" onClick={search} disabled={searching} aria-label="Search place">
          <Search />
        </Button>
        <Button
          type="button"
          variant="outline"
          onClick={useMyLocation}
          disabled={locating}
          aria-label="Use my current location"
          title="Use my current location"
        >
          <LocateFixed />
        </Button>
      </div>
      {searching && <p className="text-xs font-normal text-slate-500">Searching...</p>}
      {locating && <p className="text-xs font-normal text-slate-500">Getting your location...</p>}
      {message && <p className="text-xs font-normal text-slate-500">{message}</p>}
      {results.length > 0 && (
        <ul className="max-h-40 overflow-y-auto rounded-lg border bg-white text-sm font-normal">
          {results.map((result) => (
            <li key={result.place_id}>
              <button
                type="button"
                onClick={() => pickResult(result)}
                className="w-full px-3 py-2 text-left hover:bg-slate-100"
              >
                {result.display_name}
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="relative isolate h-72 overflow-hidden rounded-lg border lg:h-[60vh]">
        <MapContainer
          ref={setMap}
          center={initialCenter}
          zoom={value ? 17 : config.mapZoom}
          maxZoom={config.mapMaxZoom}
          className="h-full w-full cursor-crosshair"
        >
          <TileLayer url={config.tileUrl} attribution={config.tileAttribution} maxZoom={config.mapMaxZoom} />
          <ClickToPlace onChange={onChange} />
          {value && <Marker position={[value.lat, value.lng]} icon={getBinIcon("normal", null, true)} />}
        </MapContainer>
      </div>
      <p className="text-xs text-slate-500">
        {value
          ? `Lat ${value.lat.toFixed(6)}, Lng ${value.lng.toFixed(6)}. Click the map to adjust.`
          : "Search a place, use your location, or click the map to drop a pin."}
      </p>
    </div>
  )
}
