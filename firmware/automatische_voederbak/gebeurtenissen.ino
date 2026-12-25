
// Geschiedenis voor Home Assistant. Elke gebeurtenis blijft bewaard tot Home Assistant hem bevestigt.

const unsigned long HERHAAL_INTERVAL = 60000;

uint32_t oudsteSeq() {                                                    // oudste gebeurtenis die nog bewaard is
  uint32_t oudste = bevestigdSeq + 1;
  if (laatsteSeq >= oudste + MAX_GEBEURTENISSEN) {
    oudste = laatsteSeq - MAX_GEBEURTENISSEN + 1;
  };
  return oudste;
};

void meld(Soort soort, Bron bron, int klep, const char* opdracht, int poging, Reden reden, uint32_t revisie) {
  laatsteSeq++;
  int plek = laatsteSeq % MAX_GEBEURTENISSEN;
  Gebeurtenis& g = gebeurtenissen[plek];
  g.seq = laatsteSeq;
  g.tijd = nuTijd();
  g.revisie = revisie;
  g.soort = soort;
  g.bron = bron;
  g.klep = klep;
  g.poging = poging;
  g.reden = reden;
  strlcpy(gebeurtenisOpdracht[plek], opdracht, ID_LENGTE);
  bewaarGebeurtenis(g);
  stuurGebeurtenis(g);
};

void herhaalGebeurtenissen() {
  laatsteHerhaling = millis();
  for (uint32_t seq = oudsteSeq(); seq <= laatsteSeq; seq++) {
    stuurGebeurtenis(gebeurtenissen[seq % MAX_GEBEURTENISSEN]);
  };
};

void herhaalAlsNodig() {
  if (oudsteSeq() <= laatsteSeq && millis() - laatsteHerhaling >= HERHAAL_INTERVAL) {
    herhaalGebeurtenissen();
  };
};

void bevestig(const char* logboek, uint32_t seq) {                        // Home Assistant heeft alles tot en met seq verwerkt
  if (strcmp(logboek, logboekId) != 0) {
    return;
  };
  bool herhalen = herhaalNaBevestiging || seq <= bevestigdSeq;
  herhaalNaBevestiging = false;
  uint32_t nieuw = max(bevestigdSeq, min(seq, laatsteSeq));
  if (nieuw != bevestigdSeq) {
    bevestigdSeq = nieuw;
    bewaarBevestigd();
  };
  if (herhalen) {
    herhaalGebeurtenissen();
  };
};
