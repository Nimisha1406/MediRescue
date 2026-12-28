/* =========================================
   MEDIRESCUE - MAP FUNCTIONALITY
   Leaflet.js + OpenStreetMap + Geocoding + OSRM Route Preview
   ========================================= */

document.addEventListener("DOMContentLoaded", function () {

    const mapElement = document.getElementById("map");
    if (!mapElement) {
        return;
    }

    if (typeof L === "undefined") {
        console.error("Leaflet.js is not loaded.");
        return;
    }

    const geocodeUrl = mapElement.dataset.geocodeUrl || "/ambulance/api/geocode";
    const reverseUrl = mapElement.dataset.reverseUrl || "/ambulance/api/reverse-geocode";
    const routeUrl = mapElement.dataset.routeUrl || "/ambulance/api/route";

    // Default map view: Asansol
    const defaultLatitude = 23.6889;
    const defaultLongitude = 86.9661;

    // Restrict interactive map view to India
    const indiaBounds = L.latLngBounds([6.0, 67.5], [37.5, 98.0]);
    const map = L.map("map", {
        maxBounds: indiaBounds,
        maxBoundsViscosity: 0.9,
        minZoom: 5
    }).setView([defaultLatitude, defaultLongitude], 13);

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        maxZoom: 19
    }).addTo(map);

    function createPinIcon(color) {
        return L.divIcon({
            className: "medirescue-pin",
            html: `<svg width="28" height="40" viewBox="0 0 28 40" xmlns="http://www.w3.org/2000/svg">
                <path d="M14 0C6.27 0 0 6.27 0 14c0 10.5 14 26 14 26s14-15.5 14-26C28 6.27 21.73 0 14 0z" fill="${color}" stroke="#ffffff" stroke-width="2"/>
                <circle cx="14" cy="14" r="5" fill="#ffffff"/>
            </svg>`,
            iconSize: [28, 40],
            iconAnchor: [14, 40],
            popupAnchor: [0, -36]
        });
    }

    const pickupIcon = createPinIcon("#0878c9");
    const destinationIcon = createPinIcon("#e63946");

    const fields = {
        pickup: {
            text: document.getElementById("pickup_location"),
            lat: document.getElementById("pickup_latitude"),
            lon: document.getElementById("pickup_longitude"),
            searchBtn: document.getElementById("search-pickup"),
            suggestions: document.getElementById("pickup-suggestions"),
            status: document.getElementById("pickup-status"),
            marker: null,
            icon: pickupIcon,
            label: "Pickup location",
            debounceTimer: null
        },
        destination: {
            text: document.getElementById("destination"),
            lat: document.getElementById("destination_latitude"),
            lon: document.getElementById("destination_longitude"),
            searchBtn: document.getElementById("search-destination"),
            suggestions: document.getElementById("destination-suggestions"),
            status: document.getElementById("destination-status"),
            marker: null,
            icon: destinationIcon,
            label: "Destination",
            debounceTimer: null
        }
    };

    const modePickupBtn = document.getElementById("mode-pickup");
    const modeDestinationBtn = document.getElementById("mode-destination");
    const routeSummary = document.getElementById("route-summary");

    let activeMode = "pickup";
    let routeLayer = null;

    function setActiveMode(mode) {
        activeMode = mode;
        if (modePickupBtn && modeDestinationBtn) {
            if (mode === "pickup") {
                modePickupBtn.className = "btn btn-primary active";
                modeDestinationBtn.className = "btn btn-outline-danger";
            } else {
                modePickupBtn.className = "btn btn-outline-primary";
                modeDestinationBtn.className = "btn btn-danger active";
            }
        }
    }

    if (modePickupBtn) {
        modePickupBtn.addEventListener("click", () => setActiveMode("pickup"));
    }
    if (modeDestinationBtn) {
        modeDestinationBtn.addEventListener("click", () => setActiveMode("destination"));
    }

    function setStatus(kind, message, isError) {
        const el = fields[kind].status;
        if (!el) return;
        el.textContent = message || "";
        el.className = isError ? "text-danger" : "text-muted";
    }

    function hideSuggestions(kind) {
        const box = fields[kind].suggestions;
        if (box) {
            box.style.display = "none";
            box.innerHTML = "";
        }
    }

    function focusMap() {
        const pMarker = fields.pickup.marker;
        const dMarker = fields.destination.marker;

        if (pMarker && dMarker) {
            const bounds = L.latLngBounds([pMarker.getLatLng(), dMarker.getLatLng()]);
            map.fitBounds(bounds, { padding: [50, 50], maxZoom: 16 });
        } else if (pMarker) {
            map.setView(pMarker.getLatLng(), 15);
        } else if (dMarker) {
            map.setView(dMarker.getLatLng(), 15);
        }
    }

    async function updateRoutePreview() {
        if (routeLayer) {
            map.removeLayer(routeLayer);
            routeLayer = null;
        }
        if (routeSummary) {
            routeSummary.textContent = "";
        }

        const pLat = fields.pickup.lat ? fields.pickup.lat.value : "";
        const pLon = fields.pickup.lon ? fields.pickup.lon.value : "";
        const dLat = fields.destination.lat ? fields.destination.lat.value : "";
        const dLon = fields.destination.lon ? fields.destination.lon.value : "";

        if (!pLat || !pLon || !dLat || !dLon) {
            return;
        }

        try {
            const url = `${routeUrl}?pickup_lat=${encodeURIComponent(pLat)}&pickup_lon=${encodeURIComponent(pLon)}&dest_lat=${encodeURIComponent(dLat)}&dest_lon=${encodeURIComponent(dLon)}`;
            const resp = await fetch(url);
            if (!resp.ok) return;
            const data = await resp.json();

            if (data.geometry && data.geometry.coordinates) {
                const latLngs = data.geometry.coordinates.map(coord => [coord[1], coord[0]]);
                routeLayer = L.polyline(latLngs, { color: "#0878c9", weight: 5, opacity: 0.8 }).addTo(map);
            } else {
                routeLayer = L.polyline(
                    [[parseFloat(pLat), parseFloat(pLon)], [parseFloat(dLat), parseFloat(dLon)]],
                    { color: "#0878c9", weight: 3, dashArray: "8, 8", opacity: 0.8 }
                ).addTo(map);
            }

            if (routeSummary && data.distance_km !== undefined && data.distance_km !== null) {
                const timePart = data.duration_minutes !== null && data.duration_minutes !== undefined
                    ? ` | Est. ${Math.round(data.duration_minutes)} min`
                    : "";
                routeSummary.textContent = `Route distance: ${data.distance_km} km${timePart}`;
            }
        } catch (err) {
            // Silently ignore preview failures; booking still proceeds.
        }
    }

    async function reverseGeocodeAndFill(kind, lat, lon) {
        try {
            const resp = await fetch(`${reverseUrl}?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
            if (!resp.ok) return;
            const data = await resp.json();
            if (data.result && data.result.display_name && fields[kind].text) {
                fields[kind].text.value = data.result.display_name;
                setStatus(kind, "Address updated from map.", false);
            }
        } catch (err) {
            // Coordinates remain filled even if reverse geocoding is unavailable.
        }
    }

    function setPoint(kind, lat, lon, displayName, skipReverse, keepView) {
        const f = fields[kind];
        const numLat = parseFloat(lat);
        const numLon = parseFloat(lon);
        if (Number.isNaN(numLat) || Number.isNaN(numLon)) return;

        if (f.lat) f.lat.value = numLat.toFixed(6);
        if (f.lon) f.lon.value = numLon.toFixed(6);
        if (displayName && f.text) f.text.value = displayName;

        const popupText = displayName ? `${f.label}: ${displayName}` : f.label;

        if (!f.marker) {
            f.marker = L.marker([numLat, numLon], { icon: f.icon, draggable: true }).addTo(map);
            f.marker.on("dragend", function (event) {
                const pos = event.target.getLatLng();
                setPoint(kind, pos.lat, pos.lng, null, false, true);
            });
        } else {
            f.marker.setLatLng([numLat, numLon]);
        }
        f.marker.bindPopup(popupText).openPopup();

        if (!keepView) {
            focusMap();
        }
        if (!skipReverse && !displayName) {
            reverseGeocodeAndFill(kind, numLat, numLon);
        }
        updateRoutePreview();
    }

    function renderSuggestions(kind, results) {
        const box = fields[kind].suggestions;
        if (!box) return;
        box.innerHTML = "";

        if (!results || results.length === 0) {
            box.style.display = "none";
            return;
        }

        results.forEach(item => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "list-group-item list-group-item-action small text-start";

            if (item.approximate) {
                btn.innerHTML = `<span class="badge bg-warning text-dark me-1">${item.precision || "Closest area"}</span>`;
                btn.appendChild(document.createTextNode(item.display_name));
            } else if (item.precision) {
                const badgeClass = item.precision === "Exact place"
                    ? "bg-success"
                    : item.precision === "Street / Area"
                        ? "bg-primary"
                        : "bg-secondary";
                btn.innerHTML = `<span class="badge ${badgeClass} me-1">${item.precision}</span>`;
                btn.appendChild(document.createTextNode(item.display_name));
            } else {
                btn.textContent = item.display_name;
            }

            btn.addEventListener("click", function () {
                hideSuggestions(kind);
                // Keep the patient's full typed address when only the closest area matched
                const keepTypedText = item.approximate && fields[kind].text && fields[kind].text.value.trim();
                const displayToShow = keepTypedText ? fields[kind].text.value.trim() : item.display_name;
                setPoint(kind, item.lat, item.lon, displayToShow, true, false);
                if (item.approximate) {
                    setStatus(
                        kind,
                        `Exact address not mapped — pinned closest area (${item.matched_query || item.display_name}). Drag pin to exact spot.`,
                        false
                    );
                } else {
                    setStatus(kind, `Selected: (${item.lat.toFixed(5)}, ${item.lon.toFixed(5)})`, false);
                }
            });
            box.appendChild(btn);
        });

        box.style.display = "block";
    }

    async function searchLocation(kind, autoSelectFirst) {
        const f = fields[kind];
        if (!f.text) return;

        const query = f.text.value.trim();
        if (query.length < 3) {
            hideSuggestions(kind);
            if (autoSelectFirst) {
                setStatus(kind, "Enter at least 3 characters to search.", true);
            }
            return;
        }

        setStatus(kind, "Searching location...", false);

        try {
            const center = map.getCenter();
            const searchUrl = `${geocodeUrl}?q=${encodeURIComponent(query)}&bias_lat=${encodeURIComponent(center.lat.toFixed(5))}&bias_lon=${encodeURIComponent(center.lng.toFixed(5))}`;
            const resp = await fetch(searchUrl);
            if (!resp.ok) {
                setStatus(kind, "Unable to search right now. Try clicking on the map.", true);
                return;
            }
            const data = await resp.json();
            const results = data.results || [];

            if (results.length === 0) {
                hideSuggestions(kind);
                setStatus(kind, "No match found. Try adding city/state or click on the map.", true);
                return;
            }

            if (autoSelectFirst) {
                const top = results[0];
                const displayToShow = top.approximate ? query : top.display_name;
                setPoint(kind, top.lat, top.lon, displayToShow, true, false);
                if (top.approximate) {
                    setStatus(
                        kind,
                        `Exact address not mapped — pinned closest area (${top.matched_query || top.display_name}). Drag pin to exact spot.`,
                        false
                    );
                } else {
                    setStatus(kind, `Found: (${top.lat.toFixed(5)}, ${top.lon.toFixed(5)})`, false);
                }
                if (results.length > 1) {
                    renderSuggestions(kind, results);
                } else {
                    hideSuggestions(kind);
                }
            } else {
                const hasApprox = results.some(r => r.approximate);
                setStatus(
                    kind,
                    hasApprox
                        ? "Closest mapped area(s) shown — click one and drag the pin if needed."
                        : "Choose a location from the list below.",
                    false
                );
                renderSuggestions(kind, results);
            }
        } catch (err) {
            setStatus(kind, "Unable to search right now. Try clicking on the map.", true);
        }
    }

    // Wire up pickup & destination search inputs
    ["pickup", "destination"].forEach(kind => {
        const f = fields[kind];
        if (!f.text) return;

        f.text.addEventListener("focus", () => setActiveMode(kind));

        f.text.addEventListener("input", function () {
            // Clear stale coordinates whenever user edits the address manually
            if (f.lat) f.lat.value = "";
            if (f.lon) f.lon.value = "";
            setStatus(kind, "", false);

            clearTimeout(f.debounceTimer);
            if (f.text.value.trim().length < 3) {
                hideSuggestions(kind);
                return;
            }
            f.debounceTimer = setTimeout(() => {
                searchLocation(kind, false);
            }, 400);
        });

        f.text.addEventListener("keydown", function (event) {
            if (event.key === "Enter") {
                event.preventDefault();
                clearTimeout(f.debounceTimer);
                searchLocation(kind, true);
            }
        });

        if (f.searchBtn) {
            f.searchBtn.addEventListener("click", function () {
                clearTimeout(f.debounceTimer);
                setActiveMode(kind);
                searchLocation(kind, true);
            });
        }
    });

    // Hide suggestion dropdowns when clicking outside
    document.addEventListener("click", function (event) {
        ["pickup", "destination"].forEach(kind => {
            const f = fields[kind];
            if (!f.suggestions || !f.text) return;
            if (!f.suggestions.contains(event.target) && event.target !== f.text && event.target !== f.searchBtn) {
                hideSuggestions(kind);
            }
        });
    });

    // Map click places/moves whichever marker is active (pickup or destination)
    map.on("click", function (event) {
        hideSuggestions("pickup");
        hideSuggestions("destination");
        setPoint(activeMode, event.latlng.lat, event.latlng.lng, null, false, true);
        setStatus(activeMode, `Pinned on map: (${event.latlng.lat.toFixed(5)}, ${event.latlng.lng.toFixed(5)})`, false);
    });

    // Browser geolocation sets pickup marker + reverse-geocodes pickup address
    const locationButton = document.getElementById("get-location");
    if (locationButton && navigator.geolocation) {
        locationButton.addEventListener("click", function () {
            setActiveMode("pickup");
            setStatus("pickup", "Getting your current location...", false);
            navigator.geolocation.getCurrentPosition(
                function (position) {
                    const lat = position.coords.latitude;
                    const lon = position.coords.longitude;
                    setPoint("pickup", lat, lon, null, false, false);
                    setStatus("pickup", `Current location: (${lat.toFixed(5)}, ${lon.toFixed(5)})`, false);
                },
                function () {
                    setStatus("pickup", "Unable to access location. Allow permission or search above.", true);
                }
            );
        });
    }

});
