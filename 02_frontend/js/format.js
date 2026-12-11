// Formats d'affichage (Tunisie) et messages lisibles, partagés par toutes les pages.

const ESPACE_MILLIERS = '\u00a0';  // espace insécable (l'espace fine n'existe pas dans la police Outfit)

function fmtNombre(v, decimales = 3) {
    if (v == null || v === '' || isNaN(Number(v))) return '—';
    const [entier, frac] = Math.abs(Number(v)).toFixed(decimales).split('.');
    const groupes = entier.replace(/\B(?=(\d{3})+(?!\d))/g, ESPACE_MILLIERS);
    return (Number(v) < 0 ? '−' : '') + groupes + (frac ? ',' + frac : '');
}

// Montant en dinars : 17,091 DT (millimes = 3 décimales)
function fmtDT(v) {
    const n = fmtNombre(v, 3);
    return n === '—' ? n : `${n} DT`;
}

// Quantité : sans décimales si entière (432), sinon 3 décimales
function fmtQte(v) {
    if (v == null || v === '' || isNaN(Number(v))) return '—';
    return fmtNombre(v, Number.isInteger(Number(v)) ? 0 : 3);
}

// Date ISO (2024-05-03) → 03/05/2024 ; une date déjà au format jj/mm/aaaa est gardée
function fmtDate(s) {
    if (!s) return '—';
    const m = String(s).match(/^(\d{4})-(\d{2})-(\d{2})/);
    return m ? `${m[3]}/${m[2]}/${m[1]}` : String(s);
}

const LIBELLES_STATUT = {
    valide: 'Validé',
    a_verifier: 'À vérifier',
    en_attente: 'En attente',
    en_cours: 'En cours',
    traite: 'Traité',
    echec: 'Échec',
};

function libelleStatut(s) {
    if (!s) return '—';
    return LIBELLES_STATUT[s] || String(s).replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
}

function _attenduLu(message) {
    const m = String(message || '').match(/attendu\s+(-?[\d.]+|None),\s*lu\s+(-?[\d.]+|None)/);
    if (!m) return [null, null];
    const num = x => (x === 'None' ? null : Number(x));
    return [num(m[1]), num(m[2])];
}

function _ecart(lu, attendu) {
    return (lu == null || attendu == null) ? '' : `, écart de ${fmtDT(Math.abs(lu - attendu))}`;
}

// Ligne de consommation STEG dont le compteur ou le libellé apparaît dans le champ de l'alerte
function _ligneSteg(donnees, champ) {
    for (const [sec, nom, unite] of [['electricite', 'électrique', 'kWh'], ['gaz', 'de gaz', 'm³']]) {
        for (const l of ((donnees || {})[sec] || {}).lignes || []) {
            const cle = l.compteur || l.libelle;
            if (cle && String(champ || '').includes(cle)) return { ligne: l, nom, unite };
        }
    }
    return null;
}

const TAXES_STEG = {
    STEG_CONTRIBUTION_CL: 'La contribution aux collectivités locales (6)',
    STEG_CONTRIBUTION_RTT: 'La redevance RTT (7)',
    STEG_FTE_ELECTRICITE: 'La FTE électricité (8)',
    STEG_FTE_GAZ: 'La FTE gaz (9)',
};

const TOTAUX_STEG = {
    STEG_TOTAL_ELECTRICITE: 'Le total électricité (11)',
    STEG_TOTAL_GAZ: 'Le total gaz (12)',
    STEG_TOTAL_CONSO: 'Le total consommation et services (14)',
    STEG_TOTAL_TAXES: 'Le total des taxes (15)',
    STEG_MONTANT_TOTAL: 'Le montant total (16)',
    STEG_MONTANT_A_PAYER: 'Le montant à payer (19)',
};

// Alerte du backend → phrase en français ; le code technique reste disponible en infobulle.
function phraseAlerte(w, facture) {
    if (!w || typeof w !== 'object') return String(w);
    const code = w.code || '';
    const [attendu, lu] = _attenduLu(w.message);
    const lignes = (facture && facture.lignes) || [];
    const ligne = Number.isInteger(w.row_index) ? lignes[w.row_index] : null;
    const nomLigne = ligne && ligne.description ? `« ${ligne.description} »` : 'cette ligne';
    const donnees = ((facture && facture.financial_report) || {}).steg?.donnees;

    if (code === 'INVALID_LINE_TOTAL') {
        const m = String(w.message).match(/(-?[\d.]+)\s*\*\s*(-?[\d.]+)\s*!=\s*(-?[\d.]+)/);
        const detail = m ? ` (${fmtQte(Number(m[1]))} × ${fmtNombre(m[2])} = ${fmtDT(m[1] * m[2])}, lu ${fmtDT(m[3])})` : '';
        return `Le montant de ${nomLigne} ne correspond pas à quantité × prix unitaire${detail}.`;
    }
    if (code === 'INVALID_SUBTOTAL') {
        const m = String(w.message).match(/\((-?[\d.]+)\).*\((-?[\d.]+)\)/);
        return m ? `Le sous-total HT (${fmtDT(m[1])}) diffère de la somme des lignes (${fmtDT(m[2])}).`
                 : 'Le sous-total HT diffère de la somme des lignes.';
    }
    if (code === 'INVALID_TOTAL') {
        const m = String(w.message).match(/\((-?[\d.]+)\).*\((-?[\d.]+)\)/);
        return m ? `Le total TTC (${fmtDT(m[1])}) diffère de HT + taxes (${fmtDT(m[2])}).`
                 : 'Le total TTC diffère de HT + taxes.';
    }
    if (code === 'MISSING_ROWS') return "Aucune ligne de consommation n'a été lue sur la facture.";
    if (code === 'MISSING_UNIT_PRICE') return `Le prix unitaire de ${nomLigne} n'a pas été lu.`;
    if (code === 'MISSING_QUANTITY') return `La quantité de ${nomLigne} n'a pas été lue.`;
    if (code === 'MISSING_LINE_AMOUNT') return `Le montant de ${nomLigne} n'a pas été lu.`;
    if (code === 'STEG_QUANTITE_INDEX') {
        const t = _ligneSteg(donnees, w.field);
        if (t) {
            return `La consommation ${t.nom} (${fmtQte(t.ligne.quantite)} ${t.unite}) ne correspond pas aux index du compteur ` +
                   `(${fmtQte(t.ligne.index_ancien)} → ${fmtQte(t.ligne.index_nouveau)}).`;
        }
        return `La quantité facturée (${fmtQte(lu)}) ne correspond pas à la différence des index (${fmtQte(attendu)}).`;
    }
    if (code === 'STEG_INDEX_DECROISSANT') return "Le nouvel index du compteur est inférieur à l'ancien.";
    if (code === 'STEG_DATES') return 'Les dates sont incohérentes (début de période, fin de période, date limite).';
    if (code === 'STEG_TVA') {
        return `La TVA indiquée (${fmtDT(lu)}) diffère du calcul (${fmtDT(attendu)})${_ecart(lu, attendu)}.`;
    }
    if (TAXES_STEG[code]) {
        return `${TAXES_STEG[code]} indiquée (${fmtDT(lu)}) diffère du calcul Qté × P.U. (${fmtDT(attendu)})${_ecart(lu, attendu)}.`;
    }
    if (TOTAUX_STEG[code]) {
        return `${TOTAUX_STEG[code]} indiqué (${fmtDT(lu)}) diffère du calcul (${fmtDT(attendu)})${_ecart(lu, attendu)}.`;
    }
    if (code.startsWith('STEG_CHAMP_') && attendu != null) {
        return `${w.field || 'Ce champ'} : la facture indique ${fmtNombre(lu)}, le calcul donne ${fmtNombre(attendu)}.`;
    }
    return String(w.message || code);
}

// Phrase de résumé en tête des résultats
function resumeFacture(facture) {
    const steg = (facture.financial_report || {}).steg;
    const alertes = (facture.avertissements || []).length;
    const verdict = alertes === 0 ? 'tout est conforme' : `${alertes} point${alertes > 1 ? 's' : ''} à vérifier`;
    if (steg && steg.donnees) {
        const e = steg.donnees.entete || {};
        const t = String(e.type_facture || '').toUpperCase();
        const type = t.includes('INTERMEDIAIRE') ? 'intermédiaire' : t.includes('ESTIMATI') ? 'estimative'
                   : t.includes('RELEVE') ? 'sur relevé' : '';
        const periode = e.periode_du && e.periode_au ? ` du ${fmtDate(e.periode_du)} au ${fmtDate(e.periode_au)}` : '';
        const n = (steg.controles || []).filter(c => c.ok !== null).length;
        return `Facture STEG${type ? ' ' + type : ''}${periode} : ${n} contrôles, ${verdict}.`;
    }
    return `Facture${facture.vendeur ? ' ' + facture.vendeur : ''} : ${verdict}.`;
}

// Erreur HTTP → message qui dit quoi faire (jamais de trace Python)
function messageErreur(status, detail, estImage) {
    const d = typeof detail === 'string' ? detail : '';
    if (status === 401) return 'Session expirée : reconnectez-vous.';
    if (status === 404) return "Document introuvable : il a peut-être été supprimé. Relancez l'import.";
    if (status === 413 || /trop grand/i.test(d)) return 'Fichier trop lourd (20 Mo maximum) : compressez-le ou exportez-le en PDF.';
    if (status === 400 && /extension|format/i.test(d)) return 'Format non pris en charge : utilisez un PDF, JPG, PNG ou WEBP.';
    if (status === 0) return "Serveur injoignable : vérifiez que l'application est lancée, puis réessayez.";
    if (status >= 500) {
        return estImage
            ? "Lecture impossible : l'image est peut-être floue ou de travers. Reprenez la photo à plat et bien éclairée, ou importez le PDF."
            : "Lecture impossible : le fichier est peut-être protégé ou endommagé. Essayez avec un autre export PDF ou une photo nette.";
    }
    return d && !/Traceback|Error:/.test(d) ? d : `Erreur inattendue (${status}). Réessayez.`;
}
