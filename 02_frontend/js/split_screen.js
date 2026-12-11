// Logique de split_screen.html

let currentZoom = 1.0;
let currentDocId = null;
let currentSteg = null;   // contrôles STEG de la facture affichée (financial_report.steg)
let currentPreviewUrl = null;
let stegMode = false;     // true : facture STEG affichée avec le formulaire complet

function getAuthHeaders() {
    const token = localStorage.getItem('ocr_jwt');
    return token ? { 'Authorization': 'Bearer ' + token } : {};
}

function zoomDoc(delta) {
    currentZoom = Math.max(0.6, Math.min(1.6, currentZoom + delta));
    applyZoom();
}

function resetZoom() {
    currentZoom = 1.0;
    applyZoom();
}

function applyZoom() {
    document.getElementById('invoiceSheet').style.transform = `scale(${currentZoom})`;
    document.getElementById('realDocPreview').style.transform = `scale(${currentZoom})`;
    document.getElementById('zoomLevel').innerText = `${Math.round(currentZoom * 100)}%`;
}

function highlightBBox(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add('active');
}

function unhighlightBBox(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove('active');
}

function checkDiscrepancy() {
    if (stegMode) { stegUpdatePill((currentSteg || {}).controles); return; }
    const ht = parseFloat(document.getElementById('inputSubtotal').value) || 0;
    const tva = parseFloat(document.getElementById('inputTax').value) || 0;
    const ttc = parseFloat(document.getElementById('inputTotal').value) || 0;
    const delta = Math.abs((ht + tva) - ttc);

    // Vérifier aussi la cohérence des lignes : qté * P.U. et somme des lignes vs HT
    const rows = document.querySelectorAll('#itemsTableBody tr');
    let linesSum = 0;
    let hasLineCalcError = false;
    rows.forEach(row => {
        const qty = parseFloat(row.querySelector('.qty-input')?.value);
        const price = parseFloat(row.querySelector('.price-input')?.value);
        const shown = parseFloat(row.querySelector('.line-total')?.innerText);
        if (!isNaN(qty) && !isNaN(price) && !isNaN(shown)) {
            if (Math.abs((qty * price) - shown) > 0.05) {
                hasLineCalcError = true;
            }
            linesSum += shown;
        }
    });
    const linesDelta = rows.length > 0 ? Math.abs(linesSum - ht) : 0;

    document.getElementById('invSheetSubtotal').innerText = ht.toFixed(2);
    document.getElementById('invSheetTax').innerText = tva.toFixed(2);
    document.getElementById('invSheetTotal').innerText = ttc.toFixed(2);

    const pill = document.getElementById('reconciliationPill');
    const pillIcon = document.getElementById('pillIcon');
    const pillText = document.getElementById('pillText');

    if (delta > 0.05) {
        pill.className = 'status-pill status-discrepancy';
        pillIcon.innerText = '🚨';
        pillText.innerText = `ANOMALIE HT+TVA≠TTC (Δ = ${delta.toFixed(2)})`;
    } else if (hasLineCalcError) {
        pill.className = 'status-pill status-discrepancy';
        pillIcon.innerText = '🚨';
        pillText.innerText = 'ANOMALIE CALCUL LIGNE';
    } else if (rows.length > 0 && linesDelta > 0.05) {
        pill.className = 'status-pill status-discrepancy';
        pillIcon.innerText = '🚨';
        pillText.innerText = `ANOMALIE LIGNES≠HT (Δ = ${linesDelta.toFixed(2)})`;
    } else if (stegFailures(currentSteg).length > 0) {
        pill.className = 'status-pill status-discrepancy';
        pillIcon.innerText = '🚨';
        pillText.innerText = `ANOMALIE STEG : ${stegFailures(currentSteg).map(c => c.libelle).join(', ')}`;
    } else {
        pill.className = 'status-pill status-reconciled';
        pillIcon.innerText = '✅';
        pillText.innerText = `CONFORME (Δ = ${delta.toFixed(2)})`;
    }
}

// Live Financial Recalculation Engine from table rows
function recalcTotals() {
    const rows = document.querySelectorAll('#itemsTableBody tr');
    let sumHT = 0;

    rows.forEach(row => {
        const qty = parseFloat(row.querySelector('.qty-input').value) || 0;
        const price = parseFloat(row.querySelector('.price-input').value) || 0;
        const total = qty * price;
        sumHT += total;
        row.querySelector('.line-total').innerText = stegFmt(total);
    });

    if (rows.length > 0 && sumHT > 0) {
        document.getElementById('inputSubtotal').value = stegFmt(sumHT);
    }
    checkDiscrepancy();
}

function syncToSheet() {
    document.getElementById('invSheetNum').innerText = document.getElementById('inputNum').value;
    document.getElementById('invSheetDate').innerText = document.getElementById('inputDate').value;
    document.getElementById('invSheetSeller').innerText = document.getElementById('inputSeller').value;
    document.getElementById('invSheetClient').innerText = document.getElementById('inputClient').value;
}

function addNewLine(desc = 'Nouvelle Ligne Énergie', qty = 1, price = 0, explicitTotal = null) {
    const tbody = document.getElementById('itemsTableBody');
    const tr = document.createElement('tr');
    const lineTotal = explicitTotal != null ? Number(explicitTotal) : (Number(qty) || 0) * (Number(price) || 0);
    tr.innerHTML = `
        <td><input class="table-input" oninput="recalcTotals()"></td>
        <td><input class="table-input qty-input" style="text-align: center;" type="number" step="0.001" oninput="recalcTotals()"></td>
        <td><input class="table-input price-input" style="text-align: right;" type="number" step="0.001" oninput="recalcTotals()"></td>
        <td style="text-align: right; font-weight: 600; color: var(--text-heading);" class="line-total">${stegFmt(lineTotal)}</td>
    `;
    tr.querySelectorAll('input')[0].value = desc;
    tr.querySelectorAll('input')[1].value = qty;
    tr.querySelectorAll('input')[2].value = price;
    tbody.appendChild(tr);
}

async function saveAndValidate() {
    const btn = document.querySelector('.btn-validate');
    if (!currentDocId) {
        checkDiscrepancy();
        btn.innerHTML = '<span>✅</span> Validation Démo effectuée';
        return;
    }
    if (stegMode) return saveSteg();
    btn.innerHTML = '<span>⏳</span> Sauvegarde dans PostgreSQL...';
    btn.style.background = '#1f6feb';

    const lignes = [];
    document.querySelectorAll('#itemsTableBody tr').forEach(tr => {
        const inputs = tr.querySelectorAll('input');
        const qty = parseFloat(inputs[1].value) || 0;
        const price = parseFloat(inputs[2].value) || 0;
        lignes.push({
            description: inputs[0].value,
            quantite: qty,
            prix_unitaire: price,
            montant_ht: Number((qty * price).toFixed(3))
        });
    });

    const payload = {
        numero_facture: document.getElementById('inputNum').value,
        date_facture: document.getElementById('inputDate').value,
        vendeur: document.getElementById('inputSeller').value,
        client: document.getElementById('inputClient').value,
        iban: document.getElementById('inputIban').value,
        sous_total: parseFloat(document.getElementById('inputSubtotal').value),
        taxe: parseFloat(document.getElementById('inputTax').value),
        total: parseFloat(document.getElementById('inputTotal').value),
        lignes
    };

    try {
        const res = await fetch(`/documents/${currentDocId}/facture`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
            body: JSON.stringify(payload)
        });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const updated = await res.json();
        document.getElementById('inputTaxId').value = updated.statut_validation;
        checkDiscrepancy();
        btn.innerHTML = '<span>✅</span> Sauvegardé dans PostgreSQL !';
        btn.style.background = '#238636';
    } catch (e) {
        btn.innerHTML = '<span>❌</span> Erreur sauvegarde';
        btn.style.background = '#da3633';
        alert('Erreur lors de la sauvegarde : ' + e.message);
    }
}

function setStegMode(on) {
    stegMode = on;
    document.getElementById('stegForm').style.display = on ? 'flex' : 'none';
    document.getElementById('stegSummary').style.display = on ? 'grid' : 'none';
    document.getElementById('genericForm').style.display = on ? 'none' : 'block';
}

async function saveSteg() {
    const btn = document.querySelector('#stegSummary .btn-validate');
    btn.innerHTML = '<span>⏳</span> Sauvegarde dans PostgreSQL...';
    btn.style.background = '#1f6feb';
    try {
        const res = await fetch(`/documents/${currentDocId}/facture`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
            body: JSON.stringify({ donnees_steg: stegData })
        });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const updated = await res.json();
        currentSteg = (updated.financial_report || {}).steg || currentSteg;
        renderStegControls('stegControls', currentSteg);
        stegApplyControls((currentSteg || {}).controles_champs || []);
        stegUpdatePill((currentSteg || {}).controles);
        btn.innerHTML = `<span>✅</span> Sauvegardé — ${updated.statut_validation}`;
        btn.style.background = updated.statut_validation === 'valide' ? '#238636' : '#9e6a03';
    } catch (e) {
        btn.innerHTML = '<span>❌</span> Erreur sauvegarde';
        btn.style.background = '#da3633';
        alert('Erreur lors de la sauvegarde : ' + e.message);
    }
}

async function loadRealDocument(docId) {
    currentDocId = docId;
    const res = await fetch(`/documents/${docId}/facture`, { headers: getAuthHeaders() });
    if (!res.ok) return;
    const f = await res.json();

    document.getElementById('docLabel').innerHTML = `📄 Document #${docId} : <code>${f.numero_facture || 'Facture'}</code>`;
    document.getElementById('metaEngine').textContent = f.extracteur_utilise || 'PP-OCRv4';
    document.getElementById('metaConfidence').textContent = `${(Number(f.score_confiance || 0) * 100).toFixed(1)}%`;

    document.getElementById('inputNum').value = f.numero_facture || '';
    document.getElementById('inputDate').value = f.date_facture || '';
    document.getElementById('inputSeller').value = f.vendeur || '';
    document.getElementById('inputTaxId').value = f.statut_validation || '';
    document.getElementById('inputClient').value = f.client || '';
    document.getElementById('inputIban').value = f.iban || '';

    document.getElementById('inputSubtotal').value = f.sous_total != null ? stegFmt(Number(f.sous_total)) : '';
    document.getElementById('inputTax').value = f.taxe != null ? stegFmt(Number(f.taxe)) : '';
    document.getElementById('inputTotal').value = f.total != null ? stegFmt(Number(f.total)) : '';
    currentSteg = (f.financial_report || {}).steg || null;
    renderStegControls('stegControls', currentSteg);
    setStegMode(!!(currentSteg && currentSteg.donnees));
    if (stegMode) {
        document.querySelector('#stegSummary .btn-validate').innerHTML = '<span>💾</span> Enregistrer &amp; Valider';
        document.querySelector('#stegSummary .btn-validate').style.background = '';
        renderStegForm(currentSteg.donnees, currentSteg.controles_champs || []);
    }

    const tbody = document.getElementById('itemsTableBody');
    tbody.innerHTML = '';
    if (Array.isArray(f.lignes) && f.lignes.length > 0) {
        f.lignes.forEach(l => {
            const q = l.quantite != null ? l.quantite : 1;
            const p = rawLineValue(l, 'unit_price', l.prix_unitaire != null ? l.prix_unitaire : (l.montant_ht || 0));
            addNewLine(l.description || 'Ligne facture', q, p, rawLineValue(l, 'amount', l.montant_ht));
        });
    }

    // Charger l'image originale réelle du document (avec Authorization si connecté)
    const imgEl = document.getElementById('realDocPreview');
    const sheetEl = document.getElementById('invoiceSheet');
    if (currentPreviewUrl) {
        URL.revokeObjectURL(currentPreviewUrl);
        currentPreviewUrl = null;
    }
    try {
        const prevRes = await fetch(`/documents/${docId}/preview`, { headers: getAuthHeaders() });
        if (!prevRes.ok) throw new Error('HTTP ' + prevRes.status);
        const blob = await prevRes.blob();
        currentPreviewUrl = URL.createObjectURL(blob);
        imgEl.src = currentPreviewUrl;
        imgEl.style.display = 'block';
        sheetEl.style.display = 'none';
    } catch (err) {
        imgEl.style.display = 'none';
        sheetEl.style.display = 'block';
    }

    syncToSheet();
    checkDiscrepancy();
}

function onSelectDoc(val) {
    if (val === 'demo') {
        currentDocId = null;
        setStegMode(false);
        document.getElementById('realDocPreview').style.display = 'none';
        document.getElementById('invoiceSheet').style.display = 'block';
        checkDiscrepancy();
    } else {
        loadRealDocument(val);
    }
}

window.addEventListener('DOMContentLoaded', async () => {
    await stegLoadConfig();
    const params = new URLSearchParams(window.location.search);
    const targetDocId = params.get('doc_id');

    try {
        const res = await fetch('/documents/stats', { headers: getAuthHeaders() });
        if (res.ok) {
            const stats = await res.json();
            const select = document.getElementById('docSelect');
            if (stats.recent && stats.recent.length > 0) {
                select.innerHTML = '';
                stats.recent.forEach(item => {
                    const opt = document.createElement('option');
                    opt.value = item.document_id;
                    const icon = item.statut_validation === 'valide' ? '✅' : '🚨';
                    opt.textContent = `${icon} #${item.document_id} : ${item.numero_facture} — ${item.vendeur}`;
                    select.appendChild(opt);
                });
                const initialId = targetDocId || stats.recent[0].document_id;
                if (targetDocId && !Array.from(select.options).some(o => o.value === String(targetDocId))) {
                    const extraOpt = document.createElement('option');
                    extraOpt.value = String(targetDocId);
                    extraOpt.textContent = `📄 Document #${targetDocId}`;
                    select.prepend(extraOpt);
                }
                select.value = String(initialId);
                await loadRealDocument(initialId);
                return;
            }
        }
    } catch (e) {
        // Fallback demo si serveur non joignable
    }
    if (targetDocId) {
        await loadRealDocument(targetDocId);
    } else {
        checkDiscrepancy();
    }
});
