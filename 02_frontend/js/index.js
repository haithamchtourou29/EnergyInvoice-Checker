// Logique de index.html

// Montant : 2 décimales, ou 3 quand la facture est en millimes (ex. STEG 625.072)
function fmtAmount(v) {
    const n = Number(v);
    return Math.abs(Math.round(n * 100) - n * 100) > 1e-6 ? n.toFixed(3) : n.toFixed(2);
}

        // ================================================================
        // AUTH SYSTEM — JWT + Login/Register/Logout
        // ================================================================
        const API_BASE = window.location.protocol.startsWith('http')
            ? ''
            : 'http://127.0.0.1:8000';

        function switchTab(tab) {
            const isLogin = (tab === 'login');
            document.getElementById('tabLogin').className    = 'login-tab' + (isLogin ? ' active' : '');
            document.getElementById('tabRegister').className = 'login-tab' + (!isLogin ? ' active' : '');
            document.getElementById('formLogin').style.display    = isLogin ? 'block' : 'none';
            document.getElementById('formRegister').style.display = !isLogin ? 'block' : 'none';
            clearAuthMsg();
        }

        function showAuthError(msg) {
            const el = document.getElementById('loginError');
            el.textContent = msg;
            el.style.display = 'block';
            document.getElementById('loginSuccess').style.display = 'none';
        }

        function showAuthSuccess(msg) {
            const el = document.getElementById('loginSuccess');
            el.textContent = msg;
            el.style.display = 'block';
            document.getElementById('loginError').style.display = 'none';
        }

        function clearAuthMsg() {
            document.getElementById('loginError').style.display = 'none';
            document.getElementById('loginSuccess').style.display = 'none';
        }

        async function doLogin() {
            clearAuthMsg();
            const email    = document.getElementById('loginEmail').value.trim();
            const password = document.getElementById('loginPassword').value;
            if (!email || !password) { showAuthError('Veuillez remplir tous les champs.'); return; }

            const btn = document.getElementById('btnLogin');
            btn.disabled = true;
            btn.textContent = 'Connexion en cours...';

            try {
                const fd = new FormData();
                fd.append('username', email);
                fd.append('password', password);

                const res = await fetch(API_BASE + '/auth/login', {
                    method: 'POST',
                    body: fd
                });

                if (!res.ok) {
                    const err = await res.json();
                    throw new Error(err.detail || `Erreur ${res.status}`);
                }

                const data = await res.json();
                const token = data.access_token;
                localStorage.setItem('ocr_jwt', token);
                localStorage.setItem('ocr_email', email);
                onAuthSuccess(email);

            } catch (e) {
                showAuthError('❌ ' + e.message);
            } finally {
                btn.disabled = false;
                btn.textContent = 'Se connecter →';
            }
        }

        async function doRegister() {
            clearAuthMsg();
            const nom   = document.getElementById('regNom').value.trim();
            const email = document.getElementById('regEmail').value.trim();
            const pass1 = document.getElementById('regPassword').value;
            const pass2 = document.getElementById('regPassword2').value;

            if (!nom || !email || !pass1 || !pass2) { showAuthError('Veuillez remplir tous les champs.'); return; }
            if (pass1 !== pass2) { showAuthError('Les mots de passe ne correspondent pas.'); return; }
            if (pass1.length < 6) { showAuthError('Le mot de passe doit contenir au moins 6 caractères.'); return; }
            if (new TextEncoder().encode(pass1).length > 72) { showAuthError('Le mot de passe est trop long (maximum 72 caractères).'); return; }

            const btn = document.getElementById('btnRegister');
            btn.disabled = true;
            btn.textContent = 'Création en cours...';

            try {
                const res = await fetch(API_BASE + '/auth/register', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ nom, email, password: pass1, role: 'operateur' })
                });

                if (!res.ok) {
                    const err = await res.json();
                    if (res.status === 409) {
                        showAuthError('❌ Cette adresse e-mail est déjà utilisée. Redirection vers la connexion...');
                        setTimeout(() => {
                            document.getElementById('loginEmail').value = email;
                            switchTab('login');
                        }, 1800);
                        return;
                    }
                    throw new Error(err.detail || `Erreur ${res.status}`);
                }

                showAuthSuccess('✅ Compte créé ! Connexion automatique...');
                setTimeout(() => {
                    document.getElementById('regNom').value      = '';
                    document.getElementById('regEmail').value    = '';
                    document.getElementById('regPassword').value  = '';
                    document.getElementById('regPassword2').value = '';
                    document.getElementById('loginEmail').value   = email;
                    switchTab('login');
                    doLogin();
                }, 1200);

            } catch (e) {
                showAuthError('❌ ' + e.message);
            } finally {
                btn.disabled = false;
                btn.textContent = 'Créer mon compte →';
            }
        }

        function continueAsGuest() {
            sessionStorage.setItem('guest_mode', '1');
            onAuthSuccess('Mode Démo (Invité)');
        }

        function onAuthSuccess(email) {
            // Hide login overlay with fade-out
            const overlay = document.getElementById('loginOverlay');
            overlay.style.opacity = '0';
            overlay.style.transition = 'opacity 0.35s ease';
            setTimeout(() => { overlay.style.display = 'none'; }, 350);

            // Show user bar
            const userBar = document.getElementById('userBar');
            userBar.style.display = 'flex';
            document.getElementById('ubEmail').textContent = email;
            const initials = email.charAt(0).toUpperCase();
            document.getElementById('ubAvatar').textContent = initials;
            document.body.classList.add('authed');
        }

        function logout() {
            localStorage.removeItem('ocr_jwt');
            localStorage.removeItem('ocr_email');
            sessionStorage.removeItem('guest_mode');
            // Show login overlay again
            const overlay = document.getElementById('loginOverlay');
            overlay.style.opacity = '0';
            overlay.style.display = 'flex';
            requestAnimationFrame(() => {
                overlay.style.transition = 'opacity 0.3s ease';
                overlay.style.opacity = '1';
            });
            document.getElementById('userBar').style.display = 'none';
            document.body.classList.remove('authed');
            document.getElementById('loginPassword').value = '';
            clearAuthMsg();
        }

        // Attach token to all API calls — override fetch
        const _origFetch = window.fetch.bind(window);
        window.fetch = function(url, opts = {}) {
            const token = localStorage.getItem('ocr_jwt');
            if (token && typeof url === 'string' && (url.includes('/documents') || url.includes('/api') || url.includes('/export'))) {
                opts.headers = opts.headers || {};
                opts.headers['Authorization'] = 'Bearer ' + token;
            }
            return _origFetch(url, opts);
        };

        // Auto-login if token already saved
        (function checkSavedToken() {
            const token = localStorage.getItem('ocr_jwt');
            const email = localStorage.getItem('ocr_email');
            if (token && email) {
                // Verify token is still valid
                _origFetch(API_BASE + '/auth/me', {
                    headers: { 'Authorization': 'Bearer ' + token }
                }).then(r => {
                    if (r.ok) {
                        onAuthSuccess(email);
                    } else {
                        // Token expired — show login
                        localStorage.removeItem('ocr_jwt');
                        localStorage.removeItem('ocr_email');
                    }
                }).catch(() => {
                    // Network error — still show login for safety
                });
            } else if (sessionStorage.getItem('guest_mode') === '1') {
                onAuthSuccess('Mode Démo (Invité)');
            }
        })();

        // ================================================================

        let selectedEngine = 'ppocr'; // Défaut sûr : PP-OCR toujours disponible
        let mediaStream = null;

        // Helper pour construire les URLs de l'API de manière robuste
        function getApiUrl(path) {
            if (window.location.protocol.startsWith('http')) {
                return path; // Relatif : gère automatiquement hôte, port et protocoles (HTTP/HTTPS/Reverse proxy)
            }
            // Si ouvert via file:// localement, fallback sur le port par défaut 8000
            return `http://127.0.0.1:8000${path}`;
        }

        // ── Sélection moteur ──────────────────────────────────────────────────────
        function selectEngine(engine) {
            selectedEngine = engine;
            document.getElementById('cardPPOCR').className = engine === 'ppocr' ? 'engine-card selected-ppocr' : 'engine-card';
        }

        // ── Vérification disponibilité au chargement ──────────────────────────────
        async function checkEngineStatus() {
            try {
                const r = await fetch(getApiUrl('/documents/engines/status'));
                if (!r.ok) return;
                const status = await r.json();

                // PP-OCR
                const ppocr = status.ppocr;
                const ppocrBadge = document.getElementById('ppocrBadge');
                if (ppocrBadge) {
                    ppocrBadge.innerText = ppocr.available
                        ? `✅ ${ppocr.mode === 'kaggle_gpu' ? 'Kaggle GPU' : 'CPU Local'}`
                        : `⚠️ ${ppocr.reason || 'Indisponible'}`;
                }

            } catch (e) {
                // Serveur indisponible — on laisse les deux actifs (le serveur dira)
            }
        }
        window.addEventListener('load', checkEngineStatus);

        // Camera Management
        async function startCamera() {
            try {
                mediaStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
                const video = document.getElementById('videoPreview');
                video.srcObject = mediaStream;
                video.style.display = 'block';
                document.getElementById('camIcon').style.display = 'none';
                document.getElementById('startCamBtn').style.display = 'none';
                document.getElementById('snapCamBtn').style.display = 'inline-block';
            } catch (err) {
                alert("Impossible d'accéder à la caméra : " + err.message);
            }
        }

        async function captureAndProcess() {
            const video = document.getElementById('videoPreview');
            const canvas = document.getElementById('canvasSnap');
            canvas.width = video.videoWidth;
            canvas.height = video.videoHeight;
            const ctx = canvas.getContext('2d');
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

            // Stop camera stream
            if (mediaStream) {
                mediaStream.getTracks().forEach(track => track.stop());
                video.style.display = 'none';
                document.getElementById('camIcon').style.display = 'block';
                document.getElementById('startCamBtn').style.display = 'inline-block';
                document.getElementById('snapCamBtn').style.display = 'none';
            }

            canvas.toBlob(blob => {
                const file = new File([blob], "camera_scan.jpg", { type: "image/jpeg" });
                processFile(file);
            }, 'image/jpeg');
        }

        const fileInput = document.getElementById('fileInput');
        const spinner = document.getElementById('spinner');
        const statusMsg = document.getElementById('statusMsg');
        const resultsBlock = document.getElementById('resultsBlock');

        fileInput.addEventListener('change', (e) => {
            if (e.target.files.length > 0) {
                processFile(e.target.files[0]);
            }
        });

        async function processFile(file) {
            const allowedExt = ['.pdf', '.jpg', '.jpeg', '.png', '.webp'];
            const lowerName = (file.name || '').toLowerCase();
            if (!allowedExt.some(ext => lowerName.endsWith(ext))) {
                alert('Format non supporté. Formats acceptés : PDF, JPG, PNG, WEBP.');
                return;
            }
            if (file.size > 20 * 1024 * 1024) {
                alert('Le fichier dépasse la limite autorisée de 20 Mo.');
                return;
            }
            spinner.style.display = 'block';
            statusMsg.style.display = 'block';
            const engineLabels = {
                'ppocr': 'PP-OCRv4'
            };
            const engineLabel = engineLabels[selectedEngine] || selectedEngine;
            statusMsg.innerText = `Traitement en cours avec ${engineLabel}...`;
            resultsBlock.style.display = 'none';
            document.getElementById('diagnosticPanel').style.display = 'none';

            // Afficher le moteur choisi dans le diagnostic dès le début
            document.getElementById('diagChosen').innerText = engineLabel;

            const formData = new FormData();
            formData.append('file', file);
            formData.append('extractor_type', selectedEngine);

            try {
                const apiUrl = getApiUrl('/documents/upload');
                const response = await fetch(apiUrl, { method: 'POST', body: formData });

                if (!response.ok) {
                    const errBody = await response.json();
                    throw new Error(errBody.detail || `Erreur HTTP ${response.status}`);
                }

                const data = await response.json();
                displayResults(data);

            } catch (err) {
                alert(`Erreur lors de l'extraction : ${err.message}`);
            } finally {
                spinner.style.display = 'none';
                statusMsg.style.display = 'none';
            }
        }

        let _currentDocId = null;

        async function exportDocument(type) {
            if (!_currentDocId) {
                alert("Veuillez d'abord analyser un document avant de l'exporter.");
                return;
            }
            const token = localStorage.getItem('ocr_jwt');
            const url = getApiUrl(`/export/${_currentDocId}/${type}`);
            try {
                const res = await fetch(url, {
                    headers: token ? { 'Authorization': 'Bearer ' + token } : {}
                });
                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    throw new Error(err.detail || `Erreur HTTP ${res.status}`);
                }
                const blob = await res.blob();
                const downloadUrl = window.URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = downloadUrl;
                const ext = type === 'excel' ? 'xlsx' : type;
                a.download = `facture_${_currentDocId}.${ext}`;
                document.body.appendChild(a);
                a.click();
                a.remove();
                window.URL.revokeObjectURL(downloadUrl);
            } catch (err) {
                alert(`Échec du téléchargement ${type.toUpperCase()} : ${err.message}`);
            }
        }

        function displayResults(data) {
            _currentDocId = data.document_id || data.id;
            const splitBtn = document.getElementById('openSplitBtn');
            if (splitBtn && _currentDocId) {
                splitBtn.href = `/split-screen?doc_id=${_currentDocId}`;
            }

            // ── Champs facture ────────────────────────────────────────────────
            document.getElementById('invNumber').innerText  = data.numero_facture || 'N/A';
            document.getElementById('invSeller').innerText  = data.vendeur || 'N/A';
            document.getElementById('invClient').innerText  = data.client || 'N/A';
            document.getElementById('invDate').innerText    = data.date_facture || 'N/A';
            document.getElementById('invIban').innerText    = data.iban || 'N/A';
            document.getElementById('invSubtotal').innerText = data.sous_total != null ? fmtAmount(data.sous_total) : 'N/A';
            document.getElementById('invTax').innerText     = data.taxe != null      ? fmtAmount(data.taxe)      : 'N/A';
            document.getElementById('invTotal').innerText   = data.total != null     ? fmtAmount(data.total)     : 'N/A';
            renderStegControls('stegControls', (data.financial_report || {}).steg);

            // ── Panneau Alertes & Détection d'Anomalies ───────────────────────
            const alertBox = document.getElementById('anomalyAlertBox');
            const anomalyTitle = document.getElementById('anomalyTitle');
            const anomalySummary = document.getElementById('anomalySummary');
            const anomalyList = document.getElementById('anomalyList');
            const warnings = Array.isArray(data.avertissements) ? data.avertissements : [];
            const hasCriticalFin = warnings.some(w => w && ['INVALID_TOTAL', 'INVALID_SUBTOTAL', 'INVALID_LINE_TOTAL'].includes(w.code));

            if (alertBox) {
                alertBox.style.display = 'block';
                anomalyList.innerHTML = '';
                anomalySummary.textContent = data.resume_validation || '';
                const isDocValid = (data.statut_validation === 'valide') && !hasCriticalFin;
                if (isDocValid) {
                    alertBox.className = 'anomaly-box ok';
                    anomalyTitle.textContent = warnings.length === 0
                        ? '✅ Aucune anomalie détectée (HT + TVA = TTC conforme)'
                        : `✅ Cohérence financière vérifiée (${warnings.length} remarque(s) mineure(s))`;
                } else {
                    alertBox.className = 'anomaly-box warn';
                    anomalyTitle.textContent = hasCriticalFin
                        ? `🚨 Anomalie financière critique détectée (${warnings.length} alerte(s))`
                        : `⚠️ Vérification recommandée (${warnings.length} avertissement(s))`;
                }
                warnings.forEach(w => {
                    const li = document.createElement('li');
                    const sev = (w && w.severity) ? `[${w.severity}] ` : '';
                    const code = (w && w.code) ? `${w.code} — ` : '';
                    const msg = (w && w.message) ? w.message : String(w);
                    li.textContent = sev + code + msg;
                    anomalyList.appendChild(li);
                });
            }

            const timingText = data.temps_traitement_s ? ` | ${data.temps_traitement_s}s` : '';
            // Afficher le moteur RÉELLEMENT exécuté (depuis la réponse API, pas depuis selectedEngine)
            const engineUsedLabel = data.extracteur_utilise || data.engine_used_label || selectedEngine;
            document.getElementById('extractorTag').innerText = `Moteur utilisé : ${engineUsedLabel}${timingText}`;

            const pct = (data.score_confiance * 100).toFixed(0);
            const statut = (data.statut_validation || 'OK').toUpperCase();
            const badgeEl = document.getElementById('confidenceBadge');
            badgeEl.innerText = `Score : ${pct}% (${statut})`;
            badgeEl.style.background = data.statut_validation === 'valide' ? 'var(--success-glow)' : 'rgba(248,81,73,0.18)';
            badgeEl.style.color = data.statut_validation === 'valide' ? '#3fb950' : '#f85149';
            badgeEl.style.borderColor = data.statut_validation === 'valide' ? 'rgba(63,185,80,0.4)' : 'rgba(248,81,73,0.4)';

            // ── Diagnostic Panel Avancé ──────────────────────────────────────────────
            // ── Diagnostic Panel ──────────────────────────────────────────────
            const meta = data.document_consensus || {};
            document.getElementById('diagUsed').innerText       = data.engine_used_label || data.extracteur_utilise || '—';
            document.getElementById('diagOcr').innerText        = data.ocr_engine || '—';
            document.getElementById('diagEndpoint').innerText   = data.endpoint_called || '—';
            document.getElementById('diagDuration').innerText   = data.duration_ms ? `${data.duration_ms} ms` : (data.temps_traitement_s ? `${(data.temps_traitement_s * 1000).toFixed(0)} ms` : '—');
            document.getElementById('diagConfidence').innerText = data.score_confiance != null ? `${(data.score_confiance * 100).toFixed(1)}%` : '—';
            document.getElementById('diagFinValidation').innerText = data.statut_validation ? data.statut_validation.toUpperCase() : 'OK';

            const hasSummary = (data.sous_total != null && data.total != null);
            document.getElementById('diagSummaryStatus').innerText = hasSummary ? 'DETECTED' : 'NOT_FOUND';

            // Table confidences
            const confs = data.field_confidences || (meta.field_confidences || {});
            const tbodyConf = document.getElementById('diagConfidencesBody');
            if (tbodyConf) {
                tbodyConf.innerHTML = '';
                const fieldsMap = {
                    'invoice_number': 'N° Facture',
                    'seller': 'Vendeur (Émetteur)',
                    'buyer': 'Acheteur (Client)',
                    'items': 'Lignes Produits',
                    'summary': 'Récapitulatif Financier',
                    'iban': 'Coordonnées IBAN'
                };
                for (const [key, label] of Object.entries(fieldsMap)) {
                    const val = confs[key] != null ? confs[key] : 0.0;
                    const pctConf = (val * 100).toFixed(0);
                    const isOk = val >= 0.70;
                    const tr = document.createElement('tr');
                    tr.innerHTML = `
                        <td><strong>${label}</strong></td>
                        <td>${pctConf}%</td>
                        <td><span class="${isOk ? 'badge-local' : 'badge-unavailable'}" style="font-size:0.75rem;">${isOk ? '✅ VALIDATED' : '⚠️ CHECK'}</span></td>
                    `;
                    tbodyConf.appendChild(tr);
                }
            }

            document.getElementById('diagnosticPanel').style.display = 'block';

            // ── Tableau lignes produits ───────────────────────────────────────
            const tbody = document.getElementById('tableBody');
            tbody.innerHTML = '';
            const items = data.lignes || (data.table && data.table.rows ? data.table.rows : []);

            if (items && items.length > 0) {
                items.forEach((row, idx) => {
                    const tr = document.createElement('tr');
                    const no       = row.numero_ligne || (idx + 1);
                    const desc     = row.description || row.Description || row.ITEM || '—';
                    const qty      = row.quantite != null ? row.quantite : (row.Qty || row.Quantity || '—');
                    let um = '—';
                    if (row.donnees_brutes) {
                        const umKey = Object.keys(row.donnees_brutes).find(k => k.toLowerCase() === 'um' || k.toLowerCase().includes('unit'));
                        if (umKey && row.donnees_brutes[umKey]) um = row.donnees_brutes[umKey].value || '—';
                    }
                    const price     = rawLineValue(row, 'unit_price', row.prix_unitaire != null ? row.prix_unitaire : (row['Unit Price'] || '—'));
                    const amountHT  = rawLineValue(row, 'amount', row.montant_ht != null ? row.montant_ht : (row.Amount || '—'));
                    const vatRate   = row.taux_tva     != null ? `${row.taux_tva}%` : '—';
                    const amountTTC = row.montant_ttc  != null ? row.montant_ttc  : '—';

                    tr.innerHTML = `
                        <td style="color: var(--text-muted); text-align: center;">${no}.</td>
                        <td>${desc}</td>
                        <td style="text-align: center;">${qty}</td>
                        <td style="text-align: center;">${um}</td>
                        <td>${typeof price === 'number' ? fmtAmount(price) : price}</td>
                        <td>${typeof amountHT === 'number' ? fmtAmount(amountHT) : amountHT}</td>
                        <td style="text-align: center; color: #f0883e;">${vatRate}</td>
                        <td style="font-weight: 600; color: var(--accent-blue);">${typeof amountTTC === 'number' ? fmtAmount(amountTTC) : amountTTC}</td>
                    `;
                    tbody.appendChild(tr);
                });
            } else {
                tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: var(--text-muted);">Aucune ligne de produit détectée</td></tr>';
            }

            resultsBlock.style.display = 'block';
        }
