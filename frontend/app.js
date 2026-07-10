const API_BASE = location.origin + "/api";
const VORONEZH_CENTER = [51.6720, 39.1843];

const map = L.map("map", { zoomControl: false, attributionControl: false }).setView(VORONEZH_CENTER, 12);
L.control.zoom({ position: "bottomright" }).addTo(map);
L.control.attribution({ prefix: false, position: "bottomright" }).addTo(map);
L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", {
  maxZoom: 20,
  subdomains: "abcd",
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OSM</a> &copy; <a href="https://carto.com/attributions">CARTO</a>',
}).addTo(map);

const BRAND_COLORS = {
  "Лукойл": "#e4141a",
  "Роснефть": "#00854a",
  "Газпромнефть": "#0055a4",
  "Газпром": "#0055a4",
  "Татнефть": "#f5a800",
  "Shell": "#fbce07",
  "Teboil": "#004b93",
};
const DEFAULT_BRAND_COLOR = "#5b8def";

function brandColor(brand) {
  return BRAND_COLORS[brand] || DEFAULT_BRAND_COLOR;
}

const markers = new Map();
let allStations = [];
let currentStation = null;
let fuelTypes = [];
let userPos = null;

const sheet = document.getElementById("sheet");
const sheetTitle = document.getElementById("sheet-title");
const sheetAddress = document.getElementById("sheet-address");
const sheetDistance = document.getElementById("sheet-distance");
const sheetRoute = document.getElementById("sheet-route");
const sheetFavoriteBtn = document.getElementById("sheet-favorite");
const sheetPrices = document.getElementById("sheet-prices");
const fuelSelect = document.getElementById("fuel-select");
const priceInput = document.getElementById("price-input");
const priceForm = document.getElementById("price-form");
const formStatus = document.getElementById("form-status");

const filterBtn = document.getElementById("filter-btn");
const filterCount = document.getElementById("filter-count");
const filterPanel = document.getElementById("filter-panel");
const filterClose = document.getElementById("filter-close");
const filterHasPrice = document.getElementById("filter-has-price");
const filterFavoritesOnly = document.getElementById("filter-favorites-only");
const filterFuel = document.getElementById("filter-fuel");
const filterBrands = document.getElementById("filter-brands");
const filterReset = document.getElementById("filter-reset");

const favoritesBtn = document.getElementById("favorites-btn");
const favoritesCount = document.getElementById("favorites-count");

const FAVORITES_KEY = "gdebenzin:favorites";
const CLIENT_ID_KEY = "gdebenzin:client-id";

function getClientId() {
  let id = localStorage.getItem(CLIENT_ID_KEY);
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem(CLIENT_ID_KEY, id);
  }
  return id;
}

function loadFavorites() {
  try {
    return new Set(JSON.parse(localStorage.getItem(FAVORITES_KEY) || "[]"));
  } catch {
    return new Set();
  }
}
function saveFavorites(set) {
  localStorage.setItem(FAVORITES_KEY, JSON.stringify([...set]));
}
let favorites = loadFavorites();

function isFavorite(stationId) {
  return favorites.has(stationId);
}
function toggleFavorite(stationId) {
  if (favorites.has(stationId)) favorites.delete(stationId);
  else favorites.add(stationId);
  saveFavorites(favorites);
  updateFavoritesBadge();
}
function updateFavoritesBadge() {
  favoritesCount.textContent = favorites.size;
  favoritesCount.classList.toggle("hidden", favorites.size === 0);
}

const filters = {
  hasPriceOnly: false,
  favoritesOnly: false,
  fuel: "",
  brands: new Set(),
};

function haversineDistance(lat1, lon1, lat2, lon2) {
  const R = 6371000;
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

function formatDistance(meters) {
  if (meters < 1000) return `${Math.round(meters / 10) * 10} м от вас`;
  return `${(meters / 1000).toFixed(1)} км от вас`;
}

function formatAge(isoString) {
  const then = new Date(isoString);
  const diffMs = Date.now() - then.getTime();
  const mins = Math.floor(diffMs / 60000);
  if (mins < 1) return "только что";
  if (mins < 60) return `${mins} мин назад`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours} ч назад`;
  const days = Math.floor(hours / 24);
  return `${days} дн назад`;
}

function cheapestLabel(station) {
  const values = Object.values(station.prices);
  if (values.length === 0) return { text: "нет цены", hasPrice: false };
  const min = values.reduce((a, b) => (a.price < b.price ? a : b));
  return { text: min.price.toFixed(2), hasPrice: true };
}

function makePinIcon(label, hasPrice, color, brandInitial) {
  if (hasPrice) {
    return L.divIcon({
      className: "",
      html: `<div class="fuel-pin">
        <span class="fuel-pin__brand" style="background:${color}">${brandInitial}</span>
        <span class="fuel-pin__price">${label}</span>
      </div>`,
      iconSize: [0, 0],
    });
  }
  return L.divIcon({
    className: "",
    html: `<div class="fuel-pin fuel-pin--empty">
      <span class="fuel-pin__brand fuel-pin__brand--empty" style="border-color:${color}">${brandInitial}</span>
    </div>`,
    iconSize: [0, 0],
  });
}

function renderMarker(station) {
  const { text, hasPrice } = cheapestLabel(station);
  const brandInitial = (station.brand || "?").trim().charAt(0).toUpperCase();
  const icon = makePinIcon(text, hasPrice, brandColor(station.brand), brandInitial);
  let marker = markers.get(station.id);
  if (marker) {
    marker.setIcon(icon);
  } else {
    marker = L.marker([station.lat, station.lon], { icon }).addTo(map);
    marker.on("click", () => openSheet(station.id));
    markers.set(station.id, marker);
  }
  marker.stationData = station;
}

function stationMatchesFilters(station) {
  if (filters.hasPriceOnly && Object.keys(station.prices).length === 0) return false;
  if (filters.favoritesOnly && !isFavorite(station.id)) return false;
  if (filters.fuel && !(filters.fuel in station.prices)) return false;
  if (filters.brands.size > 0 && !filters.brands.has(station.brand)) return false;
  return true;
}

function applyFilters() {
  allStations.forEach((station) => {
    const marker = markers.get(station.id);
    if (!marker) return;
    const visible = stationMatchesFilters(station);
    const onMap = map.hasLayer(marker);
    if (visible && !onMap) marker.addTo(map);
    if (!visible && onMap) map.removeLayer(marker);
  });

  const activeCount =
    (filters.hasPriceOnly ? 1 : 0) +
    (filters.favoritesOnly ? 1 : 0) +
    (filters.fuel ? 1 : 0) +
    (filters.brands.size > 0 ? 1 : 0);
  filterCount.textContent = activeCount;
  filterCount.classList.toggle("hidden", activeCount === 0);
}

function renderBrandFilterList() {
  const brands = [...new Set(allStations.map((s) => s.brand))].sort((a, b) => a.localeCompare(b));
  filterBrands.innerHTML = brands
    .map(
      (b) => `<label class="brand-checkbox">
        <input type="checkbox" value="${b}" />
        <span class="brand-dot" style="background:${brandColor(b)}"></span>
        ${b}
      </label>`
    )
    .join("");
  filterBrands.querySelectorAll("input[type=checkbox]").forEach((cb) => {
    cb.addEventListener("change", () => {
      if (cb.checked) filters.brands.add(cb.value);
      else filters.brands.delete(cb.value);
      applyFilters();
    });
  });
}

async function loadStations() {
  const res = await fetch(`${API_BASE}/stations`);
  allStations = await res.json();
  allStations.forEach(renderMarker);
  renderBrandFilterList();
  applyFilters();
}

async function loadFuelTypes() {
  const res = await fetch(`${API_BASE}/fuel-types`);
  fuelTypes = await res.json();
  fuelSelect.innerHTML = fuelTypes.map((f) => `<option value="${f}">${f}</option>`).join("");
  filterFuel.innerHTML =
    `<option value="">Любой</option>` + fuelTypes.map((f) => `<option value="${f}">${f}</option>`).join("");
}

async function openSheet(stationId) {
  const res = await fetch(`${API_BASE}/stations/${stationId}`);
  const station = await res.json();
  currentStation = station;

  sheetTitle.textContent = `${station.brand} — ${station.name}`;
  sheetAddress.textContent = station.address || "";

  if (userPos) {
    const meters = haversineDistance(userPos.lat, userPos.lon, station.lat, station.lon);
    sheetDistance.textContent = formatDistance(meters);
    sheetDistance.classList.remove("hidden");
  } else {
    sheetDistance.classList.add("hidden");
  }

  sheetRoute.href = `https://yandex.ru/maps/?rtext=~${station.lat},${station.lon}&rtt=auto`;

  sheetFavoriteBtn.classList.toggle("active", isFavorite(station.id));

  const entries = Object.values(station.prices).sort((a, b) => a.fuel_type.localeCompare(b.fuel_type));
  if (entries.length === 0) {
    sheetPrices.innerHTML = `<div class="no-price-banner">
      <span class="no-price-banner__icon">⛽</span>
      <div>
        <p class="no-price-banner__title">Цен пока нет</p>
        <p class="no-price-banner__text">Будьте первым — это займёт 5 секунд</p>
      </div>
    </div>`;
  } else {
    sheetPrices.innerHTML = entries
      .map((p) => {
        const ageMs = Date.now() - new Date(p.reported_at).getTime();
        const stale = ageMs > 1000 * 60 * 60 * 24 * 3;
        const sampleNote =
          p.sample_size > 1 ? `по ${p.sample_size} отчётам` : "по 1 отчёту";
        return `<div class="price-row${stale ? " stale" : ""}">
          <span class="fuel-name">${p.fuel_type}</span>
          <span>
            <span class="price-value">${p.price.toFixed(2)} ₽</span>
            <span class="price-age">${sampleNote} · ${formatAge(p.reported_at)}</span>
          </span>
        </div>`;
      })
      .join("");
  }

  formStatus.textContent = "";
  formStatus.className = "muted";
  priceInput.value = "";
  sheet.classList.remove("hidden");
}

document.getElementById("sheet-close").addEventListener("click", () => {
  sheet.classList.add("hidden");
});

sheetFavoriteBtn.addEventListener("click", () => {
  if (!currentStation) return;
  toggleFavorite(currentStation.id);
  sheetFavoriteBtn.classList.toggle("active", isFavorite(currentStation.id));
  if (filters.favoritesOnly) applyFilters();
});

priceForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!currentStation) return;
  const fuel_type = fuelSelect.value;
  const price = parseFloat(priceInput.value);
  if (!price || price <= 0) return;

  formStatus.textContent = "Отправка...";
  formStatus.className = "muted";

  try {
    const res = await fetch(`${API_BASE}/stations/${currentStation.id}/prices`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fuel_type, price, client_id: getClientId() }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || "Ошибка");
    const updated = await res.json();
    currentStation = updated;
    renderMarker(updated);
    formStatus.textContent = "Спасибо! Цена обновлена.";
    formStatus.className = "success";
    openSheet(updated.id);
  } catch (err) {
    formStatus.textContent = "Не удалось отправить: " + err.message;
    formStatus.className = "error";
  }
});

document.getElementById("locate-btn").addEventListener("click", () => {
  if (!navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      userPos = { lat: pos.coords.latitude, lon: pos.coords.longitude };
      map.setView([pos.coords.latitude, pos.coords.longitude], 15);
      L.circleMarker([pos.coords.latitude, pos.coords.longitude], {
        radius: 7,
        color: "#1a73e8",
        fillColor: "#1a73e8",
        fillOpacity: 0.9,
        weight: 3,
      }).addTo(map);
    },
    () => alert("Не удалось определить местоположение"),
    { enableHighAccuracy: true }
  );
});

favoritesBtn.addEventListener("click", () => {
  filters.favoritesOnly = !filters.favoritesOnly;
  filterFavoritesOnly.checked = filters.favoritesOnly;
  favoritesBtn.classList.toggle("active", filters.favoritesOnly);
  applyFilters();
});

filterBtn.addEventListener("click", () => filterPanel.classList.remove("hidden"));
filterClose.addEventListener("click", () => filterPanel.classList.add("hidden"));

filterHasPrice.addEventListener("change", () => {
  filters.hasPriceOnly = filterHasPrice.checked;
  applyFilters();
});
filterFavoritesOnly.addEventListener("change", () => {
  filters.favoritesOnly = filterFavoritesOnly.checked;
  favoritesBtn.classList.toggle("active", filters.favoritesOnly);
  applyFilters();
});
filterFuel.addEventListener("change", () => {
  filters.fuel = filterFuel.value;
  applyFilters();
});
filterReset.addEventListener("click", () => {
  filters.hasPriceOnly = false;
  filters.favoritesOnly = false;
  filters.fuel = "";
  filters.brands.clear();
  filterHasPrice.checked = false;
  filterFavoritesOnly.checked = false;
  filterFuel.value = "";
  favoritesBtn.classList.remove("active");
  filterBrands.querySelectorAll("input[type=checkbox]").forEach((cb) => (cb.checked = false));
  applyFilters();
});

updateFavoritesBadge();
loadFuelTypes();
loadStations();

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  });
}
