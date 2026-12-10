"use strict";

const byId = (id) => document.getElementById(id);
const number = (value, digits = 1) => value === null || value === undefined || Number.isNaN(Number(value)) ? "—" : Number(value).toFixed(digits);
const validNumber = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
const text = (id, value) => { byId(id).textContent = value === null || value === undefined || value === "" ? "—" : String(value); };
const qualityNames = { excellent: "Excellent", good: "Bon", fair: "Correct", weak: "Faible", "very weak": "Très faible", unknown: "Inconnu" };
const operatorStates = { current: "Actuel", available: "Disponible", forbidden: "Interdit", unknown: "Inconnu" };
const qciNames = {
    1: "GBR · voix temps réel", 2: "GBR · vidéo temps réel", 3: "GBR · jeux en ligne",
    4: "GBR · streaming vidéo", 5: "Non-GBR · signalisation IMS", 6: "Non-GBR · priorité 6",
    7: "Non-GBR · priorité 7", 8: "Non-GBR · trafic standard", 9: "Non-GBR · priorité 9",
};
let chargeLimitDirty = false;

function node(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value !== undefined) element.textContent = value;
    return element;
}

function radioIcon() {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", "M4 18v-4M9 18V9M14 18V5M19 18v-7");
    svg.appendChild(path);
    return svg;
}

function signalLevel(rsrp) {
    const value = Number(rsrp);
    if (rsrp === null || rsrp === undefined || !Number.isFinite(value)) return 0;
    if (value >= -80) return 5;
    if (value >= -90) return 4;
    if (value >= -100) return 3;
    if (value >= -110) return 2;
    return 1;
}

function signalVisual(cell) {
    const rsrp = Number(cell.rsrp);
    const valid = cell.rsrp !== null && cell.rsrp !== undefined && Number.isFinite(rsrp);
    const level = signalLevel(cell.rsrp);
    const percent = valid ? Math.max(3, Math.min(100, (rsrp + 120) / 70 * 100)) : 0;
    const container = node("div", "cell-signal");
    const row = node("div", "signal-row");
    const bars = node("div", "signal-bars");
    bars.setAttribute("role", "img");
    bars.setAttribute("aria-label", `Signal ${valid ? number(rsrp) : "inconnu"} dBm, ${level} barres sur 5`);
    for (let index = 1; index <= 5; index += 1) {
        const bar = node("span", index <= level ? "on" : "");
        bar.style.setProperty("--bar-height", `${5 + index * 4}px`);
        bars.appendChild(bar);
    }
    row.appendChild(bars);
    const reading = node("div", "signal-reading");
    reading.appendChild(node("strong", "", valid ? number(rsrp) : "—"));
    reading.appendChild(node("span", "", "dBm"));
    row.appendChild(reading);
    container.appendChild(row);
    const track = node("div", "signal-track");
    const fill = node("span", "signal-fill");
    fill.style.width = `${percent}%`;
    track.appendChild(fill);
    container.appendChild(track);
    const axis = node("div", "signal-axis");
    axis.appendChild(node("span", "", "−120 · faible"));
    axis.appendChild(node("span", "", "−50 · excellent"));
    container.appendChild(axis);
    return container;
}

function bandwidthLabel(cell) {
    if (Array.isArray(cell?.bandwidths_mhz) && cell.bandwidths_mhz.length) {
        return `${cell.bandwidths_mhz.map((value) => number(value, Number.isInteger(value) ? 0 : 1)).join(" + ")} MHz`;
    }
    return cell?.bandwidth_mhz === null || cell?.bandwidth_mhz === undefined ? "—" : `${number(cell.bandwidth_mhz, 0)} MHz`;
}

function cellCard(cell) {
    const rat = cell.rat === "nr" ? "nr" : "lte";
    const serving = cell.role === "serving";
    const band = cell.band === null || cell.band === undefined ? (rat === "nr" ? "NR" : "LTE") : `${rat === "nr" ? "n" : "B"}${cell.band}`;
    const card = node("article", `cell-card ${rat} ${serving ? "serving" : "neighbor"}`);
    const top = node("div", "cell-top");
    const type = node("div", "cell-type");
    type.appendChild(node("span", "radio-icon")).appendChild(radioIcon());
    type.appendChild(node("span", "cell-band", band));
    const frequency = cell.frequency_mhz === null || cell.frequency_mhz === undefined ? "Fréquence inconnue" : `${number(cell.frequency_mhz)} MHz`;
    type.appendChild(node("span", "cell-frequency", frequency));
    top.appendChild(type);
    top.appendChild(node("span", "cell-role", serving ? "Connectée" : "Voisine"));
    card.appendChild(top);

    const identity = node("div", "cell-pci");
    identity.appendChild(node("strong", "", `PCI ${cell.pci ?? "—"}`));
    identity.appendChild(document.createTextNode(`  ·  ${rat === "nr" ? "ARFCN" : "EARFCN"} ${cell.arfcn ?? "—"}`));
    if (bandwidthLabel(cell) !== "—") identity.appendChild(node("span", "cell-bandwidth", bandwidthLabel(cell)));
    card.appendChild(identity);
    card.appendChild(signalVisual(cell));

    const metrics = node("div", "cell-metrics");
    const values = [
        ["RSRP", `${number(cell.rsrp)} dBm`],
        ["RSRQ", `${number(cell.rsrq)} dB`],
        ["SINR", `${number(cell.sinr)} dB`],
    ];
    values.forEach(([label, value]) => {
        const item = node("span", "", label);
        item.appendChild(node("strong", "", value));
        metrics.appendChild(item);
    });
    card.appendChild(metrics);
    if (serving) {
        const mcs = cell.dl_mcs !== null && cell.dl_mcs !== undefined || cell.ul_mcs !== null && cell.ul_mcs !== undefined;
        const bler = cell.dl_bler !== null && cell.dl_bler !== undefined || cell.ul_bler !== null && cell.ul_bler !== undefined;
        if (mcs || bler) {
            card.appendChild(node("div", "cell-phy",
                `MCS ↓ ${cell.dl_mcs ?? "—"} · ↑ ${cell.ul_mcs ?? "—"}   /   BLER ↓ ${number(cell.dl_bler, 2)} % · ↑ ${number(cell.ul_bler, 2)} %`));
        }
    }
    let location = "Distance indisponible · pas de Timing Advance pour cette cellule";
    if (cell.timing_advance !== null && cell.timing_advance !== undefined && cell.distance_km !== null && cell.distance_km !== undefined) {
        location = `TA ${cell.timing_advance} · ≈ ${number(cell.distance_km, 2)} km · pas de 78 m`;
    } else if (rat === "nr") {
        location = "TA mesuré sur l’ancre LTE · distance NR indisponible";
    }
    card.appendChild(node("div", "cell-location", location));
    return card;
}

function renderCells(target, cells, emptyMessage) {
    const container = byId(target);
    if (!cells.length) {
        container.replaceChildren(node("div", "empty-state", emptyMessage));
        return;
    }
    container.replaceChildren(...cells.map(cellCard));
}

function renderOperators(operators) {
    const info = operators || { state: "idle", items: [] };
    const scanning = info.state === "scanning";
    byId("scanButton").disabled = scanning;
    byId("scanButton").classList.toggle("scanning", scanning);
    text("scanLabel", scanning ? "Scan en cours…" : "Scanner les réseaux");
    if (scanning) {
        text("scanStatus", "Recherche des réseaux, sans modifier la sélection actuelle…");
    } else if (info.state === "error") {
        text("scanStatus", info.error || "Le scan a échoué.");
    } else if (info.updated) {
        text("scanStatus", `Mesure terminée à ${new Date(info.updated).toLocaleTimeString("fr-FR")}.`);
    } else {
        text("scanStatus", "Jusqu’à 99 secondes, sans changer d’opérateur.");
    }

    const statusRank = { current: 0, available: 1, unknown: 2, forbidden: 3 };
    const grouped = new Map();
    (info.items || []).forEach((operator) => {
        const previous = grouped.get(operator.plmn);
        if (!previous) {
            grouped.set(operator.plmn, { ...operator, technologies: [operator.technology] });
            return;
        }
        previous.technologies = [...new Set([...previous.technologies, operator.technology])];
        if ((statusRank[operator.status] ?? 4) < (statusRank[previous.status] ?? 4)) previous.status = operator.status;
    });
    const items = [...grouped.values()].map((operator) => ({ ...operator, technology: operator.technologies.join(" · ") })).sort((a, b) =>
        (statusRank[a.status] ?? 4) - (statusRank[b.status] ?? 4) || a.name.localeCompare(b.name, "fr"));
    if (!items.length) {
        byId("operatorList").replaceChildren(node("div", "empty-state compact-empty",
            scanning ? "Le modem recherche les réseaux…" : "Aucun scan dans cette session."));
        return;
    }
    const rows = items.map((operator) => {
        const row = node("div", "operator-item");
        const identity = node("div", "operator-name");
        identity.appendChild(node("strong", "", operator.name));
        identity.appendChild(node("span", "", `${operator.plmn} · ${operator.technology}`));
        row.appendChild(identity);
        row.appendChild(node("span", `operator-state ${operator.status}`, operatorStates[operator.status] || "Inconnu"));
        return row;
    });
    byId("operatorList").replaceChildren(...rows);
}

function renderHistogram(id, labelId, values) {
    const container = byId(id);
    if (!Array.isArray(values) || !values.length || !values.some((value) => value > 0)) {
        container.replaceChildren(node("div", "empty-state compact-empty", "Aucune distribution reçue"));
        text(labelId, "Indisponible");
        return;
    }
    const total = values.reduce((sum, value) => sum + value, 0);
    const peak = Math.max(...values);
    const dominant = values.indexOf(peak);
    const plot = node("div", "histogram-plot");
    plot.setAttribute("role", "img");
    plot.setAttribute("aria-label", `Distribution MCS, indice dominant ${dominant}, ${total} blocs`);
    values.forEach((value, index) => {
        const bar = node("span", `histogram-bar${index === dominant ? " dominant" : ""}${value === 0 ? " zero" : ""}`);
        bar.style.height = `${value === 0 ? 2 : Math.max(7, value / peak * 100)}%`;
        bar.title = `MCS ${index} · ${value} blocs · ${number(value / total * 100, 1)} %`;
        plot.appendChild(bar);
    });
    const axis = node("div", "histogram-axis");
    axis.appendChild(node("span", "", "MCS 0"));
    axis.appendChild(node("span", "", `${total} blocs`));
    axis.appendChild(node("span", "", `MCS ${values.length - 1}`));
    container.replaceChildren(plot, axis);
    text(labelId, `Dominant : MCS ${dominant}`);
}

function renderMcsScale(trackId, valueId, value) {
    const valid = Number.isInteger(value) && value >= 0 && value <= 31;
    text(valueId, valid ? `MCS ${value}` : "—");
    byId(trackId).querySelector("span").style.width = valid ? `${(value + 1) / 32 * 100}%` : "0";
}

function ambrLabel(mbps, rawKbps) {
    if (mbps !== null && mbps !== undefined) return `${number(mbps, 1)} Mbit/s`;
    return rawKbps === 4294000 ? "Plafond du modem" : "—";
}

function renderDiagnostics(cells, bearer) {
    const lte = cells.find((cell) => cell.role === "serving" && cell.rat === "lte");
    const nr = cells.find((cell) => cell.role === "serving" && cell.rat === "nr");
    text("diagLteTitle", lte ? `LTE · PCI ${lte.pci ?? "—"}` : "LTE · couche physique");
    text("diagLteBand", lte ? `B${lte.band ?? "—"}` : "—");
    text("diagLteSinr", lte ? `${number(lte.sinr)} dB` : "—");
    text("diagLteBandwidth", lte ? bandwidthLabel(lte) : "—");
    text("diagLteMcs", lte ? `↓ ${lte.dl_mcs ?? "—"} · ↑ ${lte.ul_mcs ?? "—"}` : "—");
    text("diagLteBler", lte ? `↓ ${number(lte.dl_bler, 2)} % · ↑ ${number(lte.ul_bler, 2)} %` : "—");
    renderHistogram("lteDlHistogram", "lteDlMcsLabel", lte?.dl_mcs_histogram);
    renderHistogram("lteUlHistogram", "lteUlMcsLabel", lte?.ul_mcs_histogram);

    text("diagNrTitle", nr ? `NR · PCI ${nr.pci ?? "—"}` : "NR · couche physique");
    text("diagNrBand", nr ? `n${nr.band ?? "—"}` : "—");
    text("diagNrSinr", nr ? `${number(nr.sinr)} dB` : "—");
    text("diagNrBandwidth", nr ? bandwidthLabel(nr) : "—");
    text("diagNrBler", nr ? `↓ ${number(nr.dl_bler, 2)} % · ↑ ${number(nr.ul_bler, 2)} %` : "—");
    text("diagNrIdentity", nr ? `${nr.arfcn ?? "—"} / ${nr.pci ?? "—"}` : "—");
    renderMcsScale("nrDlMcsTrack", "nrDlMcsValue", nr?.dl_mcs);
    renderMcsScale("nrUlMcsTrack", "nrUlMcsValue", nr?.ul_mcs);

    text("bearerCid", bearer ? `CID ${bearer.cid}` : "CID —");
    text("bearerQci", bearer?.qci ?? "—");
    text("bearerQciLabel", bearer ? qciNames[bearer.qci] || "Classe non documentée" : "Bearer actif indisponible");
    text("bearerDownlink", bearer ? ambrLabel(bearer.dl_mbps, bearer.raw_dl_kbps) : "—");
    text("bearerUplink", bearer ? ambrLabel(bearer.ul_mbps, bearer.raw_ul_kbps) : "—");
    text("bearerNote", bearer && (bearer.raw_dl_kbps === 4294000 || bearer.raw_ul_kbps === 4294000)
        ? "Le modem renvoie 4 294 000 kbit/s : c’est sa valeur plafond, sans limite exploitable à afficher. Ce n’est ni un débit mesuré ni un débit garanti."
        : "QCI et AMBR décrivent le bearer de données actif. L’AMBR est une limite contractuelle annoncée, jamais le débit constaté.");
    text("diagEci", lte?.cell_id ? lte.cell_id.toUpperCase() : "—");
    text("diagEnodeb", lte?.enodeb_id ?? "—");
    text("diagSector", lte?.sector_id ?? "—");
    text("diagTac", lte?.tac || "—");
}

function durationLabel(minutes) {
    if (!Number.isFinite(Number(minutes)) || Number(minutes) <= 0) return "—";
    const total = Math.round(Number(minutes));
    const hours = Math.floor(total / 60);
    const rest = total % 60;
    return hours ? `${hours} h ${String(rest).padStart(2, "0")}` : `${rest} min`;
}

function chargeLimitDescription(limit, resume) {
    if (limit === 0) return "Charge désactivée, sauf sous 5 % pour éviter une batterie vide. Le U30 peut rester alimenté par USB.";
    if (limit === 100 && !validNumber(resume)) return "Charge jusqu’à 100 %. La protection thermique reste prioritaire.";
    return `Arrêt à ${limit} %, reprise sous ${resume} %. La protection thermique reste prioritaire.`;
}

function thermalReading(id, value, battery = false) {
    const element = byId(id);
    text(id, validNumber(value) ? number(value, 1) : "—");
    element.classList.toggle("warm", validNumber(value) && Number(value) >= (battery ? 40 : 70));
    element.classList.toggle("hot", validNumber(value) && Number(value) >= (battery ? 45 : 85));
}

function renderSystem(system) {
    const battery = system.battery || {};
    const temperatures = system.temperatures || {};
    const status = String(battery.status || "").toLowerCase();
    const usbPresent = Boolean(system.usb_present);
    const statusNames = { charging: "En charge", discharging: "Décharge", full: "Chargée", "not charging": "Pas de charge" };
    text("batteryCapacity", battery.present ? number(battery.capacity, 0) : "—");
    const capacity = Number(battery.capacity);
    byId("batteryGaugeFill").style.width = battery.present && validNumber(battery.capacity) ? `${Math.max(0, Math.min(100, capacity))}%` : "0";
    text("batteryStatus", battery.present ? `${statusNames[status] || battery.status || "Présente"}${usbPresent ? " · USB présent" : ""}` : "Non détectée");
    byId("batteryStatus").classList.toggle("charging", status === "charging" || status === "full");
    byId("batteryStatus").classList.toggle("discharging", status === "discharging");
    text("batteryAutonomy", durationLabel(battery.autonomy_minutes));
    text("batteryVoltage", validNumber(battery.voltage_v) ? `${number(battery.voltage_v, 3)} V` : "—");
    text("batteryCurrent", validNumber(battery.current_ma) ? `${number(battery.current_ma, 1)} mA` : "—");
    text("batteryPower", validNumber(battery.power_w) ? `${number(battery.power_w, 2)} W` : "—");
    const flowNames = { charging: "En charge", discharging: "En décharge", full: "Charge terminée", "not charging": "Pas de charge" };
    const flow = battery.present ? flowNames[status] || "État inconnu" : "—";
    text("batteryFlow", `${flow}${usbPresent ? " · USB présent" : ""}`);
    text("batteryChipLabel", battery.present ? `${number(battery.capacity, 0)} % · ${flow}${usbPresent ? " · USB" : ""}` : "Batterie —");
    byId("batteryChip").classList.toggle("usb-present", usbPresent);
    byId("batteryChip").title = battery.present ? `Batterie ${number(battery.capacity, 0)} % · ${flow}${usbPresent ? " · USB présent" : ""}${validNumber(battery.voltage_v) ? ` · ${number(battery.voltage_v, 3)} V` : ""}` : "Batterie non détectée";
    text("batteryHealth", battery.present ? ({ good: "Bonne" }[String(battery.health || "").toLowerCase()] || battery.health || "—") : "—");
    text("batteryCharge", validNumber(battery.charge_mah) ? `${Number(battery.charge_mah).toLocaleString("fr-FR")}${validNumber(battery.charge_full_mah) ? ` / ${Number(battery.charge_full_mah).toLocaleString("fr-FR")}` : ""} mAh` : "—");
    text("batteryTemp", validNumber(battery.temp_c) ? `${number(battery.temp_c, 1)} °C` : "—");
    const charge = system.charge_limit || {};
    const configuredLimit = validNumber(charge.limit_percent) ? Math.max(0, Math.min(100, Number(charge.limit_percent))) : 100;
    if (!chargeLimitDirty) byId("chargeLimitInput").value = String(configuredLimit);
    const selectedLimit = Number(byId("chargeLimitInput").value);
    const selectedResume = selectedLimit === configuredLimit && validNumber(charge.resume_percent)
        ? Number(charge.resume_percent) : Math.max(5, selectedLimit - 5);
    text("chargeLimitValue", `${selectedLimit} %`);
    text("chargeLimitNote", chargeLimitDescription(selectedLimit, selectedResume));
    byId("chargeLimitInput").disabled = !battery.present;
    byId("chargeLimitApply").disabled = !battery.present;
    if (!battery.present) {
        text("autonomyNote", "Aucune batterie n’a été détectée.");
    } else if (Number(battery.autonomy_minutes) > 0) {
        text("autonomyNote", "Estimation d’après la charge restante et le courant de décharge actuel. Elle variera avec l’usage.");
    } else if (status === "charging" || status === "full") {
        text("autonomyNote", "La batterie est en charge : l’autonomie en décharge n’est pas estimée.");
    } else {
        text("autonomyNote", "Autonomie indisponible : la jauge ne fournit pas actuellement un courant de décharge exploitable.");
    }

    thermalReading("tempSoc", temperatures.soc);
    thermalReading("tempCpu", temperatures.cpu);
    thermalReading("tempGpu", temperatures.gpu);
    thermalReading("tempNr", temperatures.modem_nr);
    thermalReading("tempLte", temperatures.modem_lte);
    thermalReading("tempCharger", temperatures.charger);
    thermalReading("tempBoard", temperatures.board);
    thermalReading("tempBattery", temperatures.battery, true);
    const hottest = temperatures.hottest;
    text("thermalHottest", hottest ? `Max ${number(hottest.value, 1)} °C · ${hottest.name.replace(/-thmzone$/, "")}` : "Aucun capteur");
    byId("thermalBanner").hidden = !system.thermal_alarm;
    text("thermalChipLabel", validNumber(temperatures.soc) ? `SoC ${number(temperatures.soc, 1)} °C` : "SoC —");
    byId("thermalChip").classList.toggle("alarm", Boolean(system.thermal_alarm));
    byId("thermalChip").title = system.thermal_alarm ? "ALERTE THERMIQUE : la protection est active" : "Température du SoC";
    text("thermalAlertText", system.thermal_alarm ? `${hottest ? `Point chaud mesuré : ${number(hottest.value, 1)} °C. ` : ""}La protection thermique est active ; réduisez la charge de travail. La recharge peut être suspendue.` : "");

    const pd = system.usb_pd || {};
    const pdActive = Boolean(pd.enabled);
    text("usbPdState", pdActive ? "Active" : pd.configured ? "Non liée" : "Désactivée");
    byId("usbPdState").classList.toggle("on", pdActive);
    const dataRoles = { device: "Device", host: "Host" };
    const powerRoles = { sink: "Sink · reçoit", source: "Source · fournit" };
    text("usbPdDataRole", dataRoles[pd.data_role] || pd.data_role || "—");
    text("usbPdPowerRole", powerRoles[pd.power_role] || pd.power_role || "—");
    text("usbChargerType", system.usb_charger_type || "—");
    text("usbPdRevision", pd.revision ? `USB-PD ${pd.revision}` : "—");
    const contract = pd.contract || {};
    text("usbPdContract", validNumber(contract.voltage_v) && validNumber(contract.current_a)
        ? `${number(contract.voltage_v, 1)} V · ${number(contract.current_a, 1)} A${contract.usb_type ? ` · ${contract.usb_type}` : ""}` : "—");
    text("usbPdInput", validNumber(system.usb_input_limit_ma) ? `${number(Number(system.usb_input_limit_ma) / 1000, 1)} A max` : "—");
    const offers = Array.isArray(pd.offers) ? pd.offers : [];
    byId("usbPdOffers").replaceChildren(...offers.map((offer) => node("span", "pd-offer", offer)));
    text("usbPdNote", pdActive
        ? "Offres lues sur le partenaire via TCPM. Le courant du contrat est une autorisation, pas une mesure de consommation."
        : "USB-PD désactivée : aucun contrat n’est lu. La limite d’entrée affichée n’est ni un contrat ni une mesure du courant réel.");
}

function render(state) {
    const network = state.network || {};
    const signal = state.signal || {};
    const cells = Array.isArray(state.cells) ? state.cells : [];
    renderNrBands(network.nr_bands || {});
    const serving = cells.filter((cell) => cell.role === "serving");
    const neighbors = cells.filter((cell) => cell.role !== "serving").sort((a, b) => (b.rsrp ?? -999) - (a.rsrp ?? -999));

    text("operator", network.operator || "Modem indisponible");
    text("connection", network.connection || "—");
    text("registered", network.registered ? "Enregistré sur le réseau" : "Aucun enregistrement radio");
    text("plmn", `PLMN ${network.plmn || "—"}`);
    text("selection", network.selection === "auto" ? "Automatique" : network.selection === "manual" ? "Manuelle" : "—");
    text("savedMode", network.mode ? String(network.mode).toUpperCase() : "—");
    text("endc", network.endc ? "Autorisé" : "Désactivé");
    text("rsrp", number(signal.rsrp));
    text("rsrq", number(signal.rsrq));
    text("sinr", number(signal.sinr));
    text("gaugeRsrp", number(signal.rsrp, 0));
    text("quality", qualityNames[signal.quality] || "Signal");
    const rsrp = Number(signal.rsrp);
    const degrees = Number.isFinite(rsrp) ? Math.max(0, Math.min(360, (rsrp + 120) / 70 * 360)) : 0;
    byId("signalGauge").style.setProperty("--signal", `${degrees}deg`);

    text("servingCount", serving.length);
    text("neighborCount", neighbors.length);
    renderCells("servingCells", serving, network.registered ? "Aucune cellule active décodée." : "Aucune cellule connectée.");
    renderCells("neighborCells", neighbors, "Aucune cellule voisine détectée.");
    renderDiagnostics(cells, state.bearer);
    renderSystem(state.system || {});

    text("detailTechnology", network.connection || "—");
    const lte = serving.find((cell) => cell.rat === "lte");
    text("detailCell", lte && lte.cell_id ? lte.cell_id.toUpperCase() : "—");
    text("detailTac", lte && lte.tac ? lte.tac : "—");
    text("detailLocks", network.cell_locks && network.cell_locks.length ? network.cell_locks.join(", ") : "Aucun");
    const location = state.location || {};
    text("locationValue", location.available ? `≈ ${number(location.distance_m / 1000, 2)} km · TA ${location.timing_advance}` : "Timing Advance indisponible");
    text("locationMessage", location.message || "Aucune mesure de distance disponible.");
    text("distanceMain", location.available ? number(location.distance_m / 1000, 2) : "—");
    text("taMain", location.available ? `TA ${location.timing_advance} · estimation` : "Timing Advance indisponible");
    text("detailTimingAdvance", location.available ? `${location.timing_advance} · ≈ ${location.distance_m} m` : "—");
    text("detailMobileIp", network.address || "—");
    text("detailTailscale", state.tailscale && state.tailscale.ip ? state.tailscale.ip : "Indisponible");
    text("lastUpdate", state.updated ? new Date(state.updated).toLocaleTimeString("fr-FR") : "—");
    byId("tailscaleChip").classList.toggle("connected", Boolean(state.tailscale && state.tailscale.ip));
    text("tailscaleLabel", state.tailscale && state.tailscale.ip ? "Tailscale actif" : "Tailscale");
    byId("errorBanner").hidden = !state.error;
    byId("errorBanner").textContent = state.error || "";
    renderOperators(state.operators);
    renderWifi(state.wifi || {}, state.wifi_client || {});
}

async function fetchState() {
    try {
        const response = await fetch("/api/state", { cache: "no-store" });
        if (response.ok) render(await response.json());
    } catch (_) {
        // The SSE status already tells the user when the stream is reconnecting.
    }
}

function connectEvents() {
    if (!window.EventSource) {
        setInterval(fetchState, 5000);
        text("liveLabel", "Actualisation 5 s");
        return;
    }
    const events = new EventSource("/events");
    events.onopen = () => {
        byId("liveChip").classList.add("connected");
        text("liveLabel", "Temps réel");
    };
    events.addEventListener("radio", (event) => {
        try { render(JSON.parse(event.data)); } catch (_) { /* Keep the last valid frame. */ }
    });
    events.onerror = () => {
        byId("liveChip").classList.remove("connected");
        text("liveLabel", "Reconnexion");
    };
}

byId("scanButton").addEventListener("click", async () => {
    byId("scanButton").disabled = true;
    try {
        const response = await fetch("/api/scan", { method: "POST", headers: { "Accept": "application/json" } });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Le scan n’a pas pu démarrer.");
    } catch (error) {
        byId("scanButton").disabled = false;
        text("scanStatus", error.message);
    }
});

document.addEventListener("visibilitychange", () => { if (!document.hidden) fetchState(); });
fetchState();
connectEvents();


let currentWifi = {};
let nrBandsDirty = false;
let pendingNrBands = [];
let wifiFormDirty = false;

function showPage(name, updateHash = true) {
    const page = byId(`page-${name}`);
    if (!page) return;
    document.querySelectorAll(".page").forEach((element) => {
        const active = element === page;
        element.hidden = !active;
        element.classList.toggle("active", active);
    });
    document.querySelectorAll(".tab").forEach((tab) => {
        const active = tab.dataset.page === name;
        tab.classList.toggle("active", active);
        if (active) tab.setAttribute("aria-current", "page");
        else tab.removeAttribute("aria-current");
    });
    if (updateHash) history.replaceState(null, "", `#${name}`);
}

async function postJson(path, payload) {
    const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "application/json" },
        body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok || !result.ok) throw new Error(result.error || "La commande a échoué.");
    return result;
}

function renderWifi(wifi, client) {
    currentWifi = wifi;
    const enabled = Boolean(wifi.enabled);
    const clientMode = Boolean(wifi.client_mode);
    const clientText = client && client.text ? client.text : "";
    byId("wifiClientStatus").textContent = clientText;
    byId("wifiPowerButton").hidden = clientMode;
    byId("wifiLeaveButton").hidden = !clientMode;
    byId("wifiForm").hidden = clientMode;
    const clientNetwork = clientText.match(/^network\s+(.+)$/m);
    const available = wifi.ok !== false;
    text("wifiSsid", clientMode && clientNetwork ? clientNetwork[1] : wifi.ssid || "Hotspot indisponible");
    text("wifiState", wifi.client_mode ? "Mode client" : enabled ? "Activé" : "Désactivé");
    byId("wifiState").className = `wifi-state-badge ${enabled ? "on" : "off"}`;
    text("wifiBand", wifi.band ? `${wifi.band} GHz` : "—");
    text("wifiChannel", wifi.channel_live || wifi.channel || "—");
    text("wifiSecurity", wifi.security ? String(wifi.security).toUpperCase() : "—");
    const clients = Array.isArray(wifi.clients) ? wifi.clients : [];
    text("wifiClientCount", clients.length);
    byId("wifiPowerButton").textContent = enabled ? "Désactiver le hotspot" : "Activer le hotspot";
    byId("wifiPowerButton").classList.toggle("off", enabled);
    byId("wifiPowerButton").disabled = !available;
    byId("wifiSaveButton").disabled = !available;
    if (!wifiFormDirty) {
        byId("wifiSsidInput").value = wifi.ssid || "";
        byId("wifiBandInput").value = wifi.band === "2.4" ? "2.4" : "5";
        byId("wifiHiddenInput").checked = Boolean(wifi.hidden);
    }
    if (!available) text("wifiMessage", wifi.error || "Le hotspot ne répond pas.");
    if (!clients.length) {
        byId("wifiClientList").replaceChildren(node("div", "empty-state compact-empty", "Aucun client connecté."));
        return;
    }
    const rows = clients.map((client) => {
        const row = node("div", "client-item");
        row.appendChild(node("strong", "", client.name || "Appareil Wi-Fi"));
        row.appendChild(node("span", "", client.ip ? `${client.ip} · ${client.mac}` : client.mac));
        return row;
    });
    byId("wifiClientList").replaceChildren(...rows);
}

byId("wifiForm").addEventListener("input", () => { wifiFormDirty = true; });
byId("wifiPowerButton").addEventListener("click", async () => {
    const enabled = Boolean(currentWifi.enabled);
    if (enabled && !window.confirm("Désactiver le hotspot ? Les appareils Wi-Fi seront déconnectés.")) return;
    byId("wifiPowerButton").disabled = true;
    text("wifiPowerMessage", enabled ? "Arrêt du hotspot…" : "Démarrage du hotspot…");
    try {
        await postJson("/api/wifi/power", { state: enabled ? "off" : "on" });
        text("wifiPowerMessage", enabled ? "Commande d’arrêt envoyée." : "Commande de démarrage envoyée.");
    } catch (error) {
        text("wifiPowerMessage", error.message);
    } finally {
        byId("wifiPowerButton").disabled = false;
        setTimeout(fetchState, 1500);
    }
});

byId("wifiForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const request = {};
    const ssid = byId("wifiSsidInput").value;
    const password = byId("wifiPasswordInput").value;
    const band = byId("wifiBandInput").value;
    const hidden = byId("wifiHiddenInput").checked;
    if (ssid !== (currentWifi.ssid || "")) request.ssid = ssid;
    if (password) request.password = password;
    if (band !== (currentWifi.band || "5")) request.band = band;
    if (hidden !== Boolean(currentWifi.hidden)) request.hidden = hidden;
    if (!Object.keys(request).length) {
        text("wifiMessage", "Aucune modification à enregistrer.");
        return;
    }
    if (!window.confirm("Enregistrer et redémarrer le hotspot ? Les clients Wi-Fi seront déconnectés.")) return;
    byId("wifiSaveButton").disabled = true;
    text("wifiMessage", "Enregistrement et redémarrage…");
    try {
        await postJson("/api/wifi/settings", request);
        wifiFormDirty = false;
        byId("wifiPasswordInput").value = "";
        byId("wifiMessage").className = "form-message success";
        text("wifiMessage", "Réglages enregistrés. Le hotspot redémarre.");
    } catch (error) {
        byId("wifiMessage").className = "form-message error";
        text("wifiMessage", error.message);
    } finally {
        byId("wifiSaveButton").disabled = false;
        setTimeout(fetchState, 2500);
    }
});

byId("chargeLimitInput").addEventListener("input", () => {
    chargeLimitDirty = true;
    const limit = Number(byId("chargeLimitInput").value);
    text("chargeLimitValue", `${limit} %`);
    text("chargeLimitNote", chargeLimitDescription(limit, Math.max(5, limit - 5)));
    byId("chargeLimitMessage").className = "form-message";
    byId("chargeLimitMessage").textContent = "";
});

byId("chargeLimitForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const limit = Number(byId("chargeLimitInput").value);
    byId("chargeLimitApply").disabled = true;
    byId("chargeLimitMessage").className = "form-message";
    text("chargeLimitMessage", "Application de la limite…");
    try {
        await postJson("/api/system/charge-limit", { limit });
        if (Number(byId("chargeLimitInput").value) === limit) chargeLimitDirty = false;
        byId("chargeLimitMessage").className = "form-message success";
        text("chargeLimitMessage", `Limite réglée à ${limit} %. Le gestionnaire d’alimentation l’applique dans les prochaines secondes.`);
    } catch (error) {
        byId("chargeLimitMessage").className = "form-message error";
        text("chargeLimitMessage", error.message);
    } finally {
        byId("chargeLimitApply").disabled = false;
        setTimeout(fetchState, 1000);
    }
});

document.querySelectorAll(".tab").forEach((tab) => tab.addEventListener("click", () => showPage(tab.dataset.page)));
document.querySelectorAll("[data-page-link]").forEach((link) => link.addEventListener("click", (event) => {
    event.preventDefault();
    showPage(link.dataset.pageLink);
}));
window.addEventListener("hashchange", () => showPage(location.hash.slice(1), false));
showPage(["radio", "diagnostics", "system", "networks", "wifi"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "radio", false);


byId("wifiClientForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const ssid = byId("wifiClientSsid").value;
    const password = byId("wifiClientPassword").value;
    const open = byId("wifiClientOpen").checked;
    if (!open && !password) {
        text("wifiClientMessage", "Saisissez le mot de passe, ou indiquez que le réseau est ouvert.");
        return;
    }
    if (!window.confirm("Rejoindre ce réseau maintenant ? Le hotspot sera arrêté pendant le mode client.")) return;
    const request = { action: "join", ssid };
    if (open) request.open = true;
    else request.password = password;
    byId("wifiClientButton").disabled = true;
    text("wifiClientMessage", "Connexion au réseau…");
    try {
        await postJson("/api/wifi/client", request);
        byId("wifiClientPassword").value = "";
        text("wifiClientMessage", "Connexion lancée. La page se mettra à jour avec l’état du client.");
    } catch (error) {
        text("wifiClientMessage", error.message);
    } finally {
        byId("wifiClientButton").disabled = false;
        setTimeout(fetchState, 2000);
    }
});

byId("wifiLeaveButton").addEventListener("click", async () => {
    byId("wifiLeaveButton").disabled = true;
    text("wifiPowerMessage", "Retour au hotspot…");
    try {
        await postJson("/api/wifi/client", { action: "leave" });
        text("wifiPowerMessage", "Le réseau client est quitté et le hotspot redémarre.");
    } catch (error) {
        text("wifiPowerMessage", error.message);
    } finally {
        byId("wifiLeaveButton").disabled = false;
        setTimeout(fetchState, 2500);
    }
});


let nrBandsAutomatic = true;
let currentNrBandInfo = {};

function renderNrBands(info) {
    currentNrBandInfo = info;
    const supported = [...new Set(Array.isArray(info.supported) ? info.supported : [])].sort((a, b) => a - b);
    const locked = Array.isArray(info.locked) ? info.locked : [];
    nrBandsAutomatic = locked.length === 0;
    if (!nrBandsDirty) pendingNrBands = nrBandsAutomatic ? [...supported] : [...locked];
    text("nrBandsStatus", nrBandsDirty ? "Sélection non appliquée" : nrBandsAutomatic ? "Toutes · automatique" : `Verrouillées : ${locked.map((band) => `n${band}`).join(" · ")}`);
    byId("nrBandsApply").disabled = !nrBandsDirty;
    const buttons = supported.map((band) => {
        const selected = pendingNrBands.includes(band);
        const button = node("button", `band-toggle${selected ? " selected" : ""}${locked.includes(band) ? " locked" : ""}`, `n${band}`);
        button.type = "button";
        button.setAttribute("aria-pressed", selected ? "true" : "false");
        button.dataset.band = band;
        button.title = selected ? `Désactiver n${band}` : `Activer n${band}`;
        return button;
    });
    byId("nrBandToggles").replaceChildren(...buttons);
}

async function applyNrBands(bands) {
    if (!window.confirm(bands.length ? `Autoriser seulement ${bands.map((band) => `n${band}`).join(", ")} ? La pile radio redémarrera.` : "Réactiver toutes les bandes NR automatiquement ? La pile radio redémarrera.")) return;
    byId("nrBandsApply").disabled = true;
    try {
        await postJson("/api/radio/bands", { bands });
        nrBandsDirty = false;
    } catch (error) {
        byId("errorBanner").hidden = false;
        byId("errorBanner").textContent = error.message;
        return;
    }
    setTimeout(fetchState, 4000);
}

byId("nrBandToggles").addEventListener("click", (event) => {
    const button = event.target.closest(".band-toggle");
    if (!button) return;
    const band = Number(button.dataset.band);
    if (!nrBandsDirty && nrBandsAutomatic) {
        pendingNrBands = [band];
    } else if (pendingNrBands.includes(band)) {
        pendingNrBands = pendingNrBands.filter((value) => value !== band);
    } else {
        pendingNrBands = [...pendingNrBands, band].sort((a, b) => a - b);
    }
    nrBandsDirty = true;
    renderNrBands(currentNrBandInfo);
});
byId("nrBandsApply").addEventListener("click", () => applyNrBands([...pendingNrBands]));
byId("nrBandsAuto").addEventListener("click", () => applyNrBands([]));
