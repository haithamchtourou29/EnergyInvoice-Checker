// Logique de dashboard.html

        const email = localStorage.getItem('ocr_email');
        if (email) {
            document.getElementById('dashUserLabel').textContent = email;
            document.getElementById('dashAvatar').textContent = email.charAt(0).toUpperCase();
        }

        let statusChart = null;
        let supplierChart = null;

        async function loadDashboardStats() {
            const token = localStorage.getItem('ocr_jwt');
            const headers = token ? { 'Authorization': 'Bearer ' + token } : {};
            try {
                const res = await fetch('/documents/stats', { headers });
                if (!res.ok) throw new Error(messageErreur(res.status, '', false));
                const data = await res.json();

                document.getElementById('kpiTotal').textContent = data.total_factures;
                document.getElementById('kpiTotalSub').textContent = `${data.valides} validée${data.valides > 1 ? 's' : ''} · ${data.anomalies} à vérifier`;
                document.getElementById('kpiValidRate').textContent = `${fmtNombre(data.taux_validation, 1)} %`;
                document.getElementById('kpiAnomalyCount').textContent = `${data.valides} validée${data.valides > 1 ? 's' : ''} · ${data.anomalies} à vérifier`;
                document.getElementById('kpiAvgTime').textContent = `${fmtNombre(data.temps_moyen_s, 1)} s`;
                document.getElementById('kpiAvgScore').textContent = `${fmtNombre(data.score_moyen_pct, 1)} %`;
                document.getElementById('tableSyncStatus').textContent = `${data.total_factures} facture${data.total_factures > 1 ? 's' : ''}`;

                // Chart 1: Bar chart Valides vs Anomalies
                const ctxMonthly = document.getElementById('monthlyChart').getContext('2d');
                if (statusChart) statusChart.destroy();
                statusChart = new Chart(ctxMonthly, {
                    type: 'bar',
                    data: {
                        labels: ['Validées', 'À vérifier'],
                        datasets: [{
                            label: 'Nombre de factures',
                            data: [data.valides, data.anomalies],
                            backgroundColor: ['rgba(63, 185, 80, 0.7)', 'rgba(248, 81, 73, 0.7)'],
                            borderColor: ['#3fb950', '#f85149'],
                            borderWidth: 2,
                            borderRadius: 8
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { display: false } },
                        scales: {
                            x: { grid: { color: 'rgba(48, 54, 61, 0.4)' }, ticks: { color: '#c9d1d9' } },
                            y: { beginAtZero: true, ticks: { precision: 0, color: '#8b949e' }, grid: { color: 'rgba(48, 54, 61, 0.4)' } }
                        }
                    }
                });

                // Chart 2: répartition par fournisseur (toutes les factures du tableau)
                const ctxSupplier = document.getElementById('supplierChart').getContext('2d');
                if (supplierChart) supplierChart.destroy();
                const bySupplier = {};
                (data.recent || []).forEach(r => {
                    const v = r.vendeur || 'Non identifié';
                    bySupplier[v] = (bySupplier[v] || 0) + 1;
                });
                const supplierNames = Object.keys(bySupplier).sort((a, b) => bySupplier[b] - bySupplier[a]);
                supplierChart = new Chart(ctxSupplier, {
                    type: 'doughnut',
                    data: {
                        labels: supplierNames,
                        datasets: [{
                            data: supplierNames.map(n => bySupplier[n]),
                            backgroundColor: ['#58a6ff', '#3fb950', '#f0883e', '#bc8cff', '#f85149', '#d29922', '#39c5cf', '#db61a2'],
                            borderColor: '#161b22',
                            borderWidth: 3
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: { position: 'right', labels: { color: '#c9d1d9', font: { family: 'Outfit', size: 12 } } }
                        }
                    }
                });

                // Table rows
                const tbody = document.getElementById('recentInvoicesBody');
                tbody.innerHTML = '';
                if (!data.recent || data.recent.length === 0) {
                    tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:1.5rem;">Aucune facture enregistrée pour le moment. <a href="/ui" style="color:var(--accent-blue);">Importer une facture</a></td></tr>';
                    return;
                }

                data.recent.forEach(item => {
                    const tr = document.createElement('tr');
                    const isValid = item.statut_validation === 'valide';
                    const badgeClass = isValid ? 'badge-reconciled' : 'badge-warning';
                    const n = item.nb_anomalies || 0;
                    const badgeText = isValid ? 'Validé' : (n ? `À vérifier · ${n} anomalie${n > 1 ? 's' : ''}` : 'À vérifier');

                    tr.innerHTML = `
                        <td style="font-weight: 600; color: var(--text-heading);"></td>
                        <td></td>
                        <td></td>
                        <td class="num">${fmtNombre(item.sous_total)}</td>
                        <td class="num">${fmtNombre(item.taxe)}</td>
                        <td class="num" style="font-weight: 700; color: var(--accent-blue);">${fmtNombre(item.total)}</td>
                        <td><span class="badge-engine"></span></td>
                        <td>
                            <span class="badge-status ${badgeClass}">${badgeText}</span>
                            <a href="/split-screen?doc_id=${item.document_id}" class="nav-btn" style="margin-left:0.5rem;padding:0.2rem 0.5rem;font-size:0.75rem;">Ouvrir</a>
                        </td>
                    `;
                    tr.children[0].textContent = item.numero_facture;
                    tr.children[1].textContent = item.vendeur;
                    tr.children[2].textContent = fmtDate(item.date_facture);
                    tr.children[6].firstChild.textContent = item.extracteur;
                    tbody.appendChild(tr);
                });
            } catch (err) {
                document.getElementById('tableSyncStatus').textContent = 'Chargement impossible. ' + err.message;
            }
        }

        window.addEventListener('DOMContentLoaded', loadDashboardStats);
