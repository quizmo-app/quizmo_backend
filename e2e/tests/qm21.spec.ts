import { test, expect, type APIRequestContext } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, agirComme, token, lancerSeance } from '../lib/api'
import { demarrerSeance, etudiant, lot, type Spec } from '../lib/live'

captureSurEchec(test)
// Cahier QM-21 : séance d'un quiz à UNE question ; les réponses sont enregistrées via le back (pas d'écran étudiant dans cette branche).
const uid = () => Math.random().toString(36).slice(2, 6)
const QCM3 = { type: 'QCM', enonce: 'Quelle complexité ?', duree: 20, configuration: { options: [{ id: 'a', libelle: 'O(n)', correcte: true }, { id: 'b', libelle: 'O(1)', correcte: false }, { id: 'c', libelle: 'O(n²)', correcte: false }], choixMultiple: false } }
const RELIER = { type: 'RELIER', enonce: 'Relier', duree: 20, configuration: { paires: [{ gauche: 'INSERT', droite: 'Ajouter' }, { gauche: 'UPDATE', droite: 'Modifier' }, { gauche: 'DELETE', droite: 'Supprimer' }] } }
const LIBRE = { type: 'LIBRE', enonce: 'Complexité d\'un parcours ?', duree: 20, configuration: { reponsesAcceptees: ['o(n)'], sensibleCasse: false, note: true } }
const url = (s: number, q: number) => `/seances/${s}/questions/${q}/resultats`
const suivante = (r: APIRequestContext, s: number) => r.post(`${API}/sessions/${s}/question-suivante`)

/** Séance démarrée, question 1 ouverte ; `ajouter` insère participants et réponses ; `clore` ferme la question (et termine la séance). */
async function seance(request: APIRequestContext, question: object, specs: Spec[], clore = true, mode?: 'SONDAGE') {
  const c = await creerCours(request, `C-${uid()}`, 5)
  const q = await creerQuiz(request, c, 'Q1', 2, [question])
  if (mode) {
    const b = await (await request.get(`${API}/quiz/${q.idQuiz}/bareme`)).json()
    expect((await request.put(`${API}/quiz/${q.idQuiz}/bareme`, { data: { type: mode, bonusActif: false, questions: b.questions.map((x: any) => ({ idQuestion: x.idQuestion, points: 0 })) } })).status()).toBe(200)
  }
  const s = await lancerSeance(request, c, 3, [])
  const idQ = q.questions[0].idQuestion
  const participants = lot(s.idSession, idQ, specs) // en base, avant le démarrage (le back refuse une séance sans participant)
  await demarrerSeance(request, s.idSession); await suivante(request, s.idSession)
  if (clore) await suivante(request, s.idSession)
  return { c, idSession: s.idSession, idQ, participants }
}
/** 28 participants : 17 « a » (juste), 6 « b », 2 « c », 3 sans réponse. */
const jeu28: Spec[] = [
  ...Array.from({ length: 17 }, (_, i) => ({ pseudo: `Bon${i}`, correct: true, points: 900, contenu: ['a'], secondes: 4 + (i % 3) })),
  ...Array.from({ length: 6 }, (_, i) => ({ pseudo: `Faux${i}`, contenu: ['b'] })),
  ...Array.from({ length: 2 }, (_, i) => ({ pseudo: `Autre${i}`, contenu: ['c'] })),
  ...Array.from({ length: 3 }, (_, i) => ({ pseudo: `Muet${i}` })),
]

test('RR-01 Résultats en direct (QCM) : 3 étudiants sur 4 ont répondu', async ({ page, request }) => {
  const s = await seance(request, QCM3, [{ pseudo: 'Alice', correct: true, points: 900, contenu: ['a'] }, { pseudo: 'Bob', contenu: ['b'] }, { pseudo: 'Carl', contenu: ['c'] }, { pseudo: 'Dana' }])
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('Répartition des choix')).toBeVisible()
  await expect(page.getByText('Bonne réponse', { exact: true })).toBeVisible()
  await expect(page.getByText('Réponses reçues').locator('xpath=following-sibling::dd')).toHaveText('3')
  await expect(page.getByText('Sans réponse', { exact: true }).locator('xpath=following-sibling::dd')).toHaveText('1')
  await cap(page, 'RR-01_resultats')
})

test('RR-01b question:fin reçu par l\'enseignant (WebSocket)', async ({ request }) => {
  const c = await creerCours(request, `C-${uid()}`, 5); const q = await creerQuiz(request, c, 'Q1', 2, [QCM3])
  const s = await lancerSeance(request, c, 3, ['Alice']); await demarrerSeance(request, s.idSession); await suivante(request, s.idSession)
  const ws = new WebSocket(`ws://localhost:8000/api/sessions/${s.idSession}/ws`) // enseignant de démonstration (sans jeton)
  const recus: string[] = []; ws.addEventListener('message', (m) => recus.push(JSON.parse(String(m.data)).type))
  await new Promise<void>((ok, ko) => { ws.addEventListener('open', () => ok()); ws.addEventListener('error', () => ko(new Error('ws enseignant refusée'))) })
  await suivante(request, s.idSession)
  await new Promise((r) => setTimeout(r, 1000))
  console.log('RR-01b évènements enseignant:', recus.join(','))
  ws.close(); expect(recus).toContain('question:fin'); void q
})

test('RR-02 Pourcentages (17 / 6 / 2 → 68 %, 24 %, 8 %)', async ({ page, request }) => {
  const s = await seance(request, QCM3, jeu28)
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('17 (68 %)')).toBeVisible(); await expect(page.getByText('6 (24 %)')).toBeVisible(); await expect(page.getByText('2 (8 %)')).toBeVisible()
  await cap(page, 'RR-02_pourcentages')
})

test('RR-03 Taux de réussite 61 % et temps moyen', async ({ page, request }) => {
  const s = await seance(request, QCM3, jeu28)
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('Taux de réussite').locator('xpath=following-sibling::dd')).toHaveText('61 %')
  const t = await page.getByText('Temps moyen (bonnes rép.)').locator('xpath=following-sibling::dd').innerText()
  console.log('RR-03 temps moyen affiché:', t)
  expect(t).toMatch(/\d/); expect(t).toMatch(/s/)
  await cap(page, 'RR-03_taux')
})

test('RR-04 Aucune réponse', async ({ page, request }) => {
  const s = await seance(request, QCM3, [{ pseudo: 'Alice' }, { pseudo: 'Bob' }])
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('Aucune réponse', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('Taux de réussite').locator('xpath=following-sibling::dd')).toHaveText('0 %')
  await cap(page, 'RR-04_aucune_reponse')
})

test('RR-05 Avant la clôture', async ({ page, request }) => {
  const s = await seance(request, QCM3, [{ pseudo: 'Alice', correct: true, points: 900, contenu: ['a'] }], false)
  const r = await request.get(`${API}/sessions/${s.idSession}/questions/${s.idQ}/resultats`)
  console.log('RR-05 API ->', r.status(), await r.text())
  expect(r.status()).toBe(409)
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('Résultats indisponibles')).toBeVisible()
  await expect(page.getByText('Répartition des choix')).toHaveCount(0)
  await cap(page, 'RR-05_avant_cloture')
})

test('RR-06 Rechargement / RR-07 Après la séance', async ({ page, request }) => {
  const s = await seance(request, QCM3, jeu28)
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('17 (68 %)')).toBeVisible()
  await page.reload()
  await expect(page.getByText('17 (68 %)')).toBeVisible(); await expect(page.getByText('61 %')).toBeVisible()
  expect((await (await request.get(`${API}/sessions/${s.idSession}`)).json()).etat).toBe('TERMINEE')
  await cap(page, 'RR-06_07_apres_rechargement')
})

test('RR-08 Points à relier', async ({ page, request }) => {
  const bonnes = { INSERT: 'Ajouter', UPDATE: 'Modifier', DELETE: 'Supprimer' }
  const s = await seance(request, RELIER, [{ pseudo: 'Alice', correct: true, points: 900, contenu: bonnes }, { pseudo: 'Bob', contenu: { ...bonnes, UPDATE: 'Mauvaise' } }])
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('Réussite par paire')).toBeVisible()
  await expect(page.getByText('INSERT')).toBeVisible()
  const txt = await page.getByLabel('Répartition des paires à relier').innerText()
  console.log('RR-08', txt.replace(/\n+/g, ' | '))
  expect(txt).toMatch(/100 %/); expect(txt).toMatch(/50 %/)
  await cap(page, 'RR-08_paires')
})

test('RR-09 Réponse libre : regroupement O(n)/o(n), 10 lignes puis « Autres »', async ({ page, request }) => {
  const textes = ['O(n)', 'o(n)', ...Array.from({ length: 10 }, (_, i) => `faux${i}`)]
  const s = await seance(request, LIBRE, textes.map((t, i) => ({ pseudo: `P${i}`, correct: /^o\(n\)$/i.test(t), points: 0, contenu: t })))
  await page.goto(url(s.idSession, s.idQ))
  const zone = page.getByLabel('Répartition des réponses libres')
  await expect(zone).toBeVisible()
  const lignes = await zone.locator('li').count()
  const txt = await zone.innerText()
  console.log('RR-09 lignes:', lignes, '|', txt.replace(/\n+/g, ' | ').slice(0, 300))
  expect(txt.toLowerCase().match(/o\(n\)/g)?.length).toBe(1) // une seule ligne regroupée
  await expect(zone.getByText('Autres')).toBeVisible()
  await expect(zone.getByText('Acceptée')).toBeVisible()
  expect(lignes).toBe(11)
  await cap(page, 'RR-09_libre')
})

test('RR-10 Quiz Sondage', async ({ page, request }) => {
  const s = await seance(request, QCM3, [{ pseudo: 'Alice', contenu: ['a'] }, { pseudo: 'Bob', contenu: ['b'] }], true, 'SONDAGE')
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('Sondage', { exact: true })).toBeVisible()
  await expect(page.getByText('Répartition des choix')).toBeVisible()
  await expect(page.getByText('Taux de réussite')).toHaveCount(0)
  await expect(page.getByText('Bonne réponse', { exact: true })).toHaveCount(0)
  await cap(page, 'RR-10_sondage')
})

test('RR-11 Anonymat', async ({ page, request }) => {
  const s = await seance(request, QCM3, [{ pseudo: 'AliceSecrete', correct: true, points: 900, contenu: ['a'] }, { pseudo: 'BobSecret', contenu: ['b'] }])
  await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('Répartition des choix')).toBeVisible()
  expect(await page.locator('body').innerText()).not.toMatch(/AliceSecrete|BobSecret/)
  const json = await (await request.get(`${API}/sessions/${s.idSession}/questions/${s.idQ}/resultats`)).text()
  expect(json).not.toMatch(/AliceSecrete|BobSecret/)
  await cap(page, 'RR-11_anonymat')
})

test('RR-12 Côté étudiant : pas de répartition à la clôture (contenu de question:fin)', async ({ request }) => {
  const c = await creerCours(request, `C-${uid()}`, 5); const q = await creerQuiz(request, c, 'Q1', 2, [QCM3])
  const s = await lancerSeance(request, c, 3, ['Alice', 'Bob']); await demarrerSeance(request, s.idSession); await suivante(request, s.idSession)
  const w = await etudiant(s.idSession, s.participants.Alice.jeton)
  await w.repondre(q.questions[0].idQuestion, ['a'])
  await suivante(request, s.idSession)
  const fin = await w.attendre('question:fin')
  console.log('RR-12 question:fin étudiant:', JSON.stringify(fin.donnees))
  expect(JSON.stringify(fin.donnees)).not.toMatch(/repartition|pourcentage|nbReponses/i)
  test.info().annotations.push({ type: 'NT', description: 'Écran étudiant absent de cette branche (livré par qm-19) : seul le contenu de question:fin est vérifié.' })
})

test('RR-13 Droits (autre enseignant / sans jeton / session ou question inconnue)', async ({ page, request }) => {
  const s = await seance(request, QCM3, [{ pseudo: 'Alice', correct: true, points: 900, contenu: ['a'] }])
  const get = (sid: number, qid: number, h?: object) => request.get(`${API}/sessions/${sid}/questions/${qid}/resultats`, { headers: h as any })
  const codes = [(await get(s.idSession, s.idQ, { Authorization: `Bearer ${token('prof_b')}` })).status(), (await get(s.idSession, s.idQ, { Authorization: 'Bearer x' })).status(), (await get(999999, s.idQ)).status(), (await get(s.idSession, 999999)).status()]
  console.log('RR-13 API B / sans jeton / session / question ->', codes.join(' '))
  expect(codes).toEqual([403, 401, 404, 404])
  await agirComme(page, 'prof_b'); await page.goto(url(s.idSession, s.idQ))
  await expect(page.getByText('Résultats indisponibles')).toBeVisible(); await cap(page, 'RR-13_B')
  await agirComme(page, 'enseignantA', -60); await page.goto(url(s.idSession, s.idQ)); await page.waitForLoadState('networkidle')
  await cap(page, 'RR-13_sans_jeton')
  console.log('RR-13 sans jeton:', page.url(), (await page.locator('body').innerText()).slice(0, 120).replace(/\n/g, ' '))
})

test('RR-14 Base indisponible', async () => { test.skip(true, 'Panne base simulée : non réalisable depuis le navigateur sans modifier le serveur (couvert par pytest).') })
