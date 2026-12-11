// Panneau « Contrôles STEG » partagé par /ui et /split-screen.
// Données : facture.financial_report.steg = { controles: [...], montants: {...} }

function stegFmt(v) {
    if (v == null || v === '') return '—';
    if (typeof v !== 'number') return String(v);
    return Math.abs(Math.round(v * 100) - v * 100) > 1e-6 ? v.toFixed(3) : v.toFixed(2);
}

// Valeur exacte d'une ligne : la base arrondit P.U. et montants à 2 décimales,
// donnees_brutes conserve la valeur lue (ex. P.U. STEG 0.176).
function rawLineValue(line, key, fallback) {
    const raw = line && line.donnees_brutes && line.donnees_brutes[key];
    const v = raw && raw.value;
    return (typeof v === 'number') ? v : fallback;
}

// Valeur d'un contrôle pour l'affichage : quantités sans décimales inutiles, montants en millimes,
// dates ISO converties en jj/mm/aaaa.
function stegValeur(v, code) {
    if (v == null || v === '') return '—';
    if (typeof v === 'string') return v.replace(/(\d{4})-(\d{2})-(\d{2})/g, '$3/$2/$1');
    return /QUANTITE|INDEX/.test(code || '') ? fmtQte(v) : fmtNombre(v);
}

function stegFailures(steg) {
    return (steg && Array.isArray(steg.controles)) ? steg.controles.filter(c => c.ok === false) : [];
}

function renderStegControls(containerId, steg) {
    const box = document.getElementById(containerId);
    if (!box) return;
    if (!steg || !Array.isArray(steg.controles)) {
        box.style.display = 'none';
        box.innerHTML = '';
        return;
    }
    const m = steg.montants || {};
    const fails = stegFailures(steg);
    const checked = steg.controles.filter(c => c.ok !== null).length;
    const okCount = steg.controles.filter(c => c.ok === true).length;

    const recap = [
        ['Total Consommation & Services (14)', m.total_conso_services],
        ['TOTAL TAXES (15)', m.total_taxes],
        ['MONTANT TOTAL (16)', m.montant_total],
        ['Arriérés (17)', m.arrieres],
        ['Paiements précédents (18)', m.paiements_precedents],
        ['Montant à payer (19)', m.montant_a_payer],
    ].map(([k, v]) => `<div class="steg-amount"><span>${k}</span><strong>${fmtDT(v)}</strong></div>`).join('');

    const rows = steg.controles.map(c => {
        const icon = c.ok === true ? '✓' : (c.ok === false ? '✗' : '–');
        const cls = c.ok === false ? 'steg-fail' : (c.ok === null ? 'steg-na' : 'steg-ok');
        return `<tr class="${cls}"><td class="steg-icon">${icon}</td><td>${c.libelle}</td><td class="steg-rule">${c.regle}</td>
                <td class="steg-num">${stegValeur(c.attendu, c.code)}</td><td class="steg-num">${stegValeur(c.lu, c.code)}</td></tr>`;
    }).join('');

    box.style.display = 'block';
    box.innerHTML = `
        <div class="steg-head ${fails.length ? 'steg-head-fail' : 'steg-head-ok'}">
            <span>Contrôles STEG : ${okCount}/${checked} conformes</span>
            <span>${fails.length ? `${fails.length} anomalie${fails.length > 1 ? 's' : ''}` : 'Facture cohérente'}</span>
        </div>
        <div class="steg-amounts">${recap}</div>
        <table class="steg-table">
            <thead><tr><th></th><th>Rubrique</th><th>Règle</th><th>Attendu</th><th>Lu sur la facture</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>`;
}
