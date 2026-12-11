// Formulaire complet de la facture STEG (Split-Screen).
// Les données suivent la structure `donnees_steg` du backend (steg_layout.empty_steg) ;
// chaque champ porte data-path="section.sous_champ.index.cle". Les contrôles sont calculés
// par le backend (POST /documents/steg/controles) : une seule définition des règles.

let stegData = null;          // donnees_steg en cours d'édition
let stegPvLabels = {};        // libellés PV configurables (app/config/steg_pv.json)
let stegLigneVide = null;
let stegCheckTimer = null;

const STEG_COLS = [  // colonnes EXACTES du tableau « Consommation & Services »
    ['puissance', 'Puissance / Débit', 'القوة / الإنسياب', 'num'],
    ['nb_mois', 'Nbre de mois', 'عدد الأشهر', 'num'],
    ['index_ancien', 'Index ancien', 'العداد القديم', 'num'],
    ['index_nouveau', 'Index nouveau', 'العداد الجديد', 'num'],
    ['quantite', 'Quantité (1)', 'الكمية', 'num'],
    ['moyenne_mensuelle', 'Moyenne mensuelle (2)', 'المعدل الشهري', 'num'],
    ['pu', 'P.U. (3)', 'سعر الوحدة', 'num'],
    ['montant_ht', 'Montant HT (4)', 'المبلغ بإستثناء الأداءات', 'money'],
    ['tva', 'TVA %', 'نسبة الأداء', 'num'],
];
const STEG_SERVICE_COLS = [
    ['solde_precedent', 'Solde précédent', 'الرصيد القديم', 'money'],
    ['solde_restant', 'Solde restant dû', 'الرصيد المتبقي', 'money'],
    ['echeances_restantes', 'Échéances restant dues', 'الأقساط المتبقية', 'num'],
    ['mt_echeance', 'Mt échéances', 'مبلغ القسط', 'money'],
    ['tva', 'TVA %', 'نسبة الأداء', 'num'],
];
const STEG_TAXES = [
    ['contribution_cl', 'Contribution CL (6)', 'المساهمة لفائدة الجماعات المحلية'],
    ['contribution_rtt', 'Contribution RTT (7)', 'المساهمة لفائدة الإذاعة والتلفزة'],
    ['fte_electricite', 'FTE Électricité (8)', 'صندوق الانتقال الطاقي (كهرباء)'],
    ['fte_gaz', 'FTE Gaz (9)', 'صندوق الانتقال الطاقي (غاز)'],
    ['tva', 'TVA (10)', 'الأداء على القيمة المضافة'],
];

// ── Accès aux données par chemin ─────────────────────────────────────────
function stegGet(obj, path) {
    return path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), obj);
}
function stegSet(obj, path, value) {
    const keys = path.split('.');
    let o = obj;
    keys.slice(0, -1).forEach(k => { if (o[k] == null) o[k] = {}; o = o[k]; });
    o[keys[keys.length - 1]] = value;
}
function stegEsc(v) {
    return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
}
function stegShow(v, type) {
    if (v === null || v === undefined || v === '') return '';
    if (type === 'money' && !isNaN(Number(v))) return Number(v).toFixed(3);
    return v;
}

// ── Construction des champs ──────────────────────────────────────────────
function sfLabel(fr, ar) {
    return `<label><span class="sf-fr">${fr}</span>${ar ? `<span class="sf-ar" dir="rtl" lang="ar">${ar}</span>` : ''}</label>`;
}
function sfInput(path, type = 'text', extra = '') {
    const v = stegGet(stegData, path);
    const inputType = type === 'date' ? 'date' : (type === 'text' ? 'text' : 'number');
    const step = type === 'money' ? ' step="0.001"' : (type === 'num' ? ' step="any"' : '');
    return `<span class="sf-cell"><input class="sf-input" type="${inputType}"${step} data-path="${path}" data-type="${type}"
        value="${stegEsc(stegShow(v, type))}" oninput="stegOnInput(this)" ${extra}><span class="sf-badge" hidden></span></span>`;
}
function sfField(fr, ar, path, type = 'text', extra = '') {
    return `<div class="sf-field">${sfLabel(fr, ar)}${sfInput(path, type, extra)}</div>`;
}
function sfSection(title, ar, body, id = '') {
    return `<section class="sf-section" ${id ? `id="${id}"` : ''}><h4><span>${title}</span><span class="sf-ar" dir="rtl" lang="ar">${ar}</span></h4>${body}</section>`;
}

function sfLineTable(base, title) {
    const rows = stegGet(stegData, base) || [];
    const head = `<tr><th>${sfLabel('Libellé (N° compteur + usage)', 'البيانات')}</th>${STEG_COLS.map(c => `<th>${sfLabel(c[1], c[2])}</th>`).join('')}<th></th></tr>`;
    const body = rows.map((r, i) => `<tr>
        <td class="sf-lib">${sfInput(`${base}.${i}.compteur`, 'text', 'placeholder="N° compteur"')}${sfInput(`${base}.${i}.libelle`, 'text', 'placeholder="Usage"')}</td>
        ${STEG_COLS.map(c => `<td>${sfInput(`${base}.${i}.${c[0]}`, c[3])}</td>`).join('')}
        <td><button class="sf-del" title="Supprimer la ligne" onclick="stegRemoveRow('${base}', ${i})">✕</button></td></tr>`).join('');
    return `<div class="sf-sub"><div class="sf-subhead">${title}<button class="sf-add" onclick="stegAddRow('${base}')">+ ligne</button></div>
        <div class="sf-scroll"><table class="sf-table"><thead>${head}</thead><tbody>${body || `<tr><td colspan="${STEG_COLS.length + 2}" class="sf-empty">Aucune ligne</td></tr>`}</tbody></table></div></div>`;
}

function sfServicesTable() {
    const rows = stegData.services.lignes || [];
    const head = `<tr><th>${sfLabel('Libellé', 'البيانات')}</th>${STEG_SERVICE_COLS.map(c => `<th>${sfLabel(c[1], c[2])}</th>`).join('')}<th></th></tr>`;
    const body = rows.map((r, i) => `<tr><td class="sf-lib">${sfInput(`services.lignes.${i}.libelle`)}</td>
        ${STEG_SERVICE_COLS.map(c => `<td>${sfInput(`services.lignes.${i}.${c[0]}`, c[3])}</td>`).join('')}
        <td><button class="sf-del" onclick="stegRemoveRow('services.lignes', ${i})">✕</button></td></tr>`).join('');
    return `<div class="sf-sub"><div class="sf-subhead">Lignes de services<button class="sf-add" onclick="stegAddRow('services.lignes')">+ ligne</button></div>
        <div class="sf-scroll"><table class="sf-table"><thead>${head}</thead><tbody>${body || `<tr><td colspan="${STEG_SERVICE_COLS.length + 2}" class="sf-empty">Aucun service</td></tr>`}</tbody></table></div></div>`;
}

function sfPvSection() {
    const L = stegPvLabels.libelles_formulaire || {};
    const pv = stegData.photovoltaique;
    const idx = k => `<div class="sf-pv-index"><strong>${L[k] || k}</strong>
        ${sfField('Index ancien', 'العداد القديم', `photovoltaique.${k}.ancien`, 'num')}
        ${sfField('Index nouveau', 'العداد الجديد', `photovoltaique.${k}.nouveau`, 'num')}
        ${sfField('Quantité (kWh)', 'الكمية', `photovoltaique.${k}.quantite`, 'num')}</div>`;
    return `<div class="sf-sub sf-pv" id="sfPv" ${pv.actif ? '' : 'hidden'}>
        <div class="sf-subhead">☀️ Photovoltaïque / autoproduction BT (PROSOL Elec) <span class="sf-ar" dir="rtl" lang="ar">الإنتاج الذاتي للكهرباء</span></div>
        <div class="sf-grid">
            ${sfField(L.puissance_kwc || 'Puissance PV (kWc)', 'القدرة المركزة', 'photovoltaique.puissance_kwc', 'num')}
            ${sfField(L.compteur || 'N° compteur bidirectionnel', 'رقم العداد ثنائي الاتجاه', 'photovoltaique.compteur')}
        </div>
        <div class="sf-pv-grid">${idx('soutirage')}${idx('injection')}</div>
        <div class="sf-grid">
            ${sfField(L.report_precedent || "Report d'excédent précédent (kWh)", 'الفائض المرحل السابق', 'photovoltaique.report_precedent', 'num')}
            ${sfField(L.energie_nette || 'Énergie nette (kWh)', 'الطاقة الصافية', 'photovoltaique.energie_nette', 'num')}
            ${sfField(L.excedent_reporte || 'Excédent reporté (kWh)', 'الفائض المرحل', 'photovoltaique.excedent_reporte', 'num')}
        </div>
        <div class="sf-grid">
            ${sfField((L.rachat || 'Excédent racheté') + ' — qté', 'الكمية', 'photovoltaique.rachat.quantite', 'num')}
            ${sfField('Prix', 'السعر', 'photovoltaique.rachat.pu', 'num')}
            ${sfField('Montant', 'المبلغ', 'photovoltaique.rachat.montant', 'money')}
        </div>
        <p class="sf-note">Énergie nette = soutirage − injection − report (si positive) ; sinon 0 facturé et excédent reporté = |écart|.
        Libellés modifiables dans <code>01_backend/app/config/steg_pv.json</code>.</p></div>`;
}

function renderStegForm(donnees, champs) {
    stegData = JSON.parse(JSON.stringify(donnees));
    const e = 'entete';
    const typeOpts = ['FACTURE SUR RELEVE', 'FACTURE ESTIMATIVE'];
    const curType = stegData.entete.type_facture || '';
    const typeSel = `<div class="sf-field">${sfLabel('Type de facture', 'نوع الفاتورة')}<span class="sf-cell">
        <select class="sf-input" data-path="entete.type_facture" data-type="text" onchange="stegOnInput(this)">
        ${[...typeOpts, ...(curType && !typeOpts.includes(curType) ? [curType] : []), 'autre'].map(o => `<option ${o === curType ? 'selected' : ''}>${o}</option>`).join('')}
        </select><span class="sf-badge" hidden></span></span></div>`;

    const html = [
        sfSection('1. En-tête', 'رأس الفاتورة', `<div class="sf-grid">
            ${sfField('Fournisseur', 'المزود', `${e}.fournisseur`, 'text', 'readonly')}
            ${sfField('District', 'الإقليم', `${e}.district`)}
            ${sfField('Référence client', 'المرجع', `${e}.reference`)}
            ${sfField('Nom du client', 'الحريف', `${e}.client_nom`)}
            ${sfField('Adresse du client', 'العنوان', `${e}.client_adresse`)}
            ${sfField('Code-barres (référence)', 'الرمز الشريطي', `${e}.code_barres`)}
            ${sfField('N° Dépannage', 'رقم التدخل', `${e}.n_depannage`)}
            ${typeSel}
            ${sfField('Période du', 'من', `${e}.periode_du`, 'date')}
            ${sfField('Période au', 'إلى', `${e}.periode_au`, 'date')}
            ${sfField("Date d'émission / impression", 'تاريخ الإصدار', `${e}.date_emission`, 'date')}
        </div>`),
        sfSection('2. Consommation &amp; Services', 'الإستهلاك والخدمات', `
            <div class="sf-band">⚡ Électricité <span class="sf-ar" dir="rtl" lang="ar">كهرباء</span>
                <label class="sf-pv-toggle"><input type="checkbox" id="sfPvToggle" ${stegData.photovoltaique.actif ? 'checked' : ''} onchange="stegTogglePv(this.checked)"> client PV</label></div>
            ${sfLineTable('electricite.lignes', 'Lignes de consommation')}
            ${sfLineTable('electricite.redevances', 'Redevances fixes (5) — المعاليم القارة')}
            <div class="sf-grid sf-total">${sfField('Total Électricité (11)', 'مجموع الكهرباء', 'electricite.total', 'money')}</div>
            ${sfPvSection()}
            <div class="sf-band">🔥 Gaz <span class="sf-ar" dir="rtl" lang="ar">غاز</span></div>
            ${sfLineTable('gaz.lignes', 'Lignes de consommation')}
            ${sfLineTable('gaz.redevances', 'Redevances fixes (5) — المعاليم القارة')}
            <div class="sf-grid sf-total">${sfField('Total Gaz (12)', 'مجموع الغاز', 'gaz.total', 'money')}</div>
            <div class="sf-band">🧾 Services <span class="sf-ar" dir="rtl" lang="ar">خدمات</span></div>
            ${sfServicesTable()}
            <div class="sf-grid sf-total">${sfField('Total Services (13)', 'مجموع الخدمات', 'services.total', 'money')}
                ${sfField('Total Consommation &amp; Services (14)', 'مجموع الإستهلاك والخدمات', 'total_conso_services', 'money')}</div>`),
        sfSection('3. Taxes', 'الأداءات', `<div class="sf-scroll"><table class="sf-table sf-taxes">
            <thead><tr><th></th><th>${sfLabel('Qté', 'الكمية')}</th><th>${sfLabel('P.U', 'سعر الوحدة')}</th><th>${sfLabel('Total', 'المجموع')}</th></tr></thead>
            <tbody>${STEG_TAXES.map(t => `<tr><td>${sfLabel(t[1], t[2])}</td><td>${sfInput(`taxes.${t[0]}.qte`, 'num')}</td>
                <td>${sfInput(`taxes.${t[0]}.pu`, 'num')}</td><td>${sfInput(`taxes.${t[0]}.total`, 'money')}</td></tr>`).join('')}
                <tr class="sf-total-row"><td>${sfLabel('TOTAL TAXES (15)', 'مجموع الأداءات')}</td><td></td><td></td><td>${sfInput('taxes.total', 'money')}</td></tr>
            </tbody></table></div>`),
        sfSection('4. Montants', 'المبالغ', `<div class="sf-grid">
            ${sfField('MONTANT TOTAL (16)', 'المبلغ الجملي', 'montants.montant_total', 'money')}
            ${sfField('Arriérés (17)', 'غير مسدد', 'montants.arrieres', 'money')}
            ${sfField('Paiements précédents (18)', 'دفوعات سابقة', 'montants.paiements_precedents', 'money')}
            ${sfField('Montant à payer (19)', 'المبلغ المطلوب دفعه', 'montants.montant_a_payer', 'money')}
            <div class="sf-field sf-wide">${sfLabel('Montant en lettres', 'المبلغ بلسان القلم')}${sfInput('montants.montant_lettres')}</div>
            ${sfField('Date limite de paiement', 'الرجاء الدفع قبل', 'montants.date_limite', 'date')}
            ${sfField('Date prochaine relève', 'التاريخ المقبل لقراءة العداد', 'montants.date_prochaine_releve', 'date')}
        </div>`),
        sfSection('5. Bulletin de versement CCP', 'حوالة بريدية', `<div class="sf-grid">
            ${sfField('Code', 'ر.م', 'ccp.code')}
            ${sfField('Montant', 'المبلغ', 'ccp.montant', 'money')}
            ${sfField('Référence', 'المرجع', 'ccp.reference')}
            ${sfField('Clé', 'المفتاح', 'ccp.cle')}
            <div class="sf-field sf-wide">${sfLabel("N° d'autorisation CCP", 'رقم الترخيص')}${sfInput('ccp.autorisation', 'text', 'readonly')}</div>
        </div>`),
    ].join('');
    document.getElementById('stegForm').innerHTML = html;
    stegApplyControls(champs || []);
    stegUpdateSummary();
}

// ── Édition ──────────────────────────────────────────────────────────────
function stegOnInput(el) {
    const type = el.dataset.type;
    let v = el.value;
    if (type === 'num' || type === 'money') v = v === '' ? null : Number(v);
    else if (v === '' || v === 'autre') v = v === 'autre' ? 'autre' : null;
    stegSet(stegData, el.dataset.path, v);
    stegUpdateSummary();
    clearTimeout(stegCheckTimer);
    stegCheckTimer = setTimeout(stegRefreshControls, 350);
}

function stegAddRow(base) {
    const rows = stegGet(stegData, base);
    const blank = base.startsWith('services')
        ? { libelle: null, solde_precedent: null, solde_restant: null, echeances_restantes: null, mt_echeance: null, tva: null }
        : JSON.parse(JSON.stringify(stegLigneVide || {}));
    rows.push(blank);
    renderStegForm(stegData, []);
    stegRefreshControls();
}

function stegRemoveRow(base, i) {
    stegGet(stegData, base).splice(i, 1);
    renderStegForm(stegData, []);
    stegRefreshControls();
}

function stegTogglePv(on) {
    stegData.photovoltaique.actif = on;
    document.getElementById('sfPv').hidden = !on;
    stegRefreshControls();
}

// ── Contrôles (backend) et badges ────────────────────────────────────────
async function stegRefreshControls() {
    if (!stegData) return;
    try {
        const res = await fetch('/documents/steg/controles', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ donnees_steg: stegData })
        });
        if (!res.ok) return;
        const out = await res.json();
        stegApplyControls(out.controles_champs || []);
        currentSteg = { ...(currentSteg || {}), controles: out.controles };
        renderStegControls('stegControls', currentSteg);
        stegUpdatePill(out.controles);
    } catch (e) { /* serveur injoignable : badges inchangés */ }
}

function stegApplyControls(champs) {
    document.querySelectorAll('#stegForm .sf-input').forEach(inp => {
        inp.classList.remove('sf-ko', 'sf-ok');
        const b = inp.parentElement.querySelector('.sf-badge');
        if (b) { b.hidden = true; b.textContent = ''; }
    });
    champs.forEach(c => {
        const inp = document.querySelector(`#stegForm .sf-input[data-path="${c.champ}"]`);
        if (!inp) return;
        if (c.ok) { inp.classList.add('sf-ok'); return; }
        inp.classList.add('sf-ko');
        const b = inp.parentElement.querySelector('.sf-badge');
        b.hidden = false;
        b.textContent = `≠ ${c.attendu}`;
        b.title = `${c.libelle} : ${c.regle} → attendu ${c.attendu}, lu ${c.lu}`;
    });
}

function stegUpdatePill(controles) {
    const ko = (controles || []).filter(c => c.ok === false);
    const pill = document.getElementById('reconciliationPill');
    if (ko.length) {
        pill.className = 'status-pill status-discrepancy';
        document.getElementById('pillIcon').innerText = '🚨';
        document.getElementById('pillText').innerText = `ANOMALIE STEG : ${ko.map(c => c.libelle).join(', ')}`;
    } else {
        pill.className = 'status-pill status-reconciled';
        document.getElementById('pillIcon').innerText = '✅';
        document.getElementById('pillText').innerText = 'CONFORME — contrôles STEG';
    }
}

function stegUpdateSummary() {
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v == null || v === '' ? '—' : Number(v).toFixed(3); };
    set('sum14', stegData.total_conso_services);
    set('sum15', stegData.taxes.total);
    set('sum16', stegData.montants.montant_total);
    set('sum19', stegData.montants.montant_a_payer);
}

async function stegLoadConfig() {
    try {
        const res = await fetch('/documents/steg/config');
        if (res.ok) {
            const c = await res.json();
            stegPvLabels = c.pv || {};
            stegLigneVide = c.ligne_vide;
        }
    } catch (e) { /* libellés par défaut */ }
}
