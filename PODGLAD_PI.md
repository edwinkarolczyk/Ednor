# Ednor Operator: Android i Raspberry Pi Zero

W Ednorze: **Rozkrój → Karta operatora → Podgląd na Android / Pi**.
Po obliczeniu lub wczytaniu rozkroju zapisz `ednor-operator.html`. Plik można otworzyć
bezpośrednio w przeglądarce telefonu po skopiowaniu; ekran nie potrzebuje internetu.

## Podgląd przez lokalne Wi-Fi

Wystarczy jedno Pi Zero z systemem Raspberry Pi OS Lite odpowiednim dla modelu.
Zero W i Zero 2 W mają Wi-Fi, Zero bez W wymaga adaptera USB do sieci.
W zaufanej sieci lokalnej można wykonać próbę, kopiując sam plik HTML do osobnego
katalogu na Pi (np. przez SFTP) i wyświetlając tylko ten katalog:

```sh
mkdir -p "$HOME/ednor-operator"
# Do tego katalogu skopiuj plik ednor-operator.html.
python3 -m http.server 8080 --bind ADRES_IP_PI --directory "$HOME/ednor-operator"
```

Zastąp `ADRES_IP_PI` lokalnym adresem Pi. Na telefonie w tej samej sieci otwórz
`http://ADRES_IP_PI:8080/ednor-operator.html`. Nie wystawiaj portu do internetu
i nie udostępniaj katalogu z magazynem Ednora. Zatrzymanie serwera: Ctrl+C.
Plik jest jedynie kopią podglądu; po ponownym eksporcie podmień go na Pi.

## Wtyczki: wybór maszyny

W zakładce **Wtyczki** wybierz profil. Wybór zapisuje się lokalnie i trafia
do kolejnych eksportów HTML. Można go zmienić bez przeliczania zapisanych kalkulacji.

- **Piła:** 0°…+60°, −60°…0°, −45°…+60° lub −60°…+45°. Podsumowanie i plik
  HTML wskazują końce detali poza wybranym zakresem. Porównanie stosuje znak
  podany na rysunku; nie obraca profilu ani nie przelicza kątów dla sterownika.
- **Laser CNC / plazma CNC:** osobne profile obrotnicy 360°. Kąt obrotu profilu
  nie oznacza skosu głowicy. To tryb podglądu detali, bez sprawdzania wykonalności
  skosów, bez ścieżki palnika i bez komend CNC.
- **Bez wyboru maszyny:** stare kalkulacje i zwykły podgląd działają bez ograniczeń
  konkretnej maszyny. Zmiana profilu nie zmienia magazynu ani optymalizacji.

## Co pokazuje i czego nie robi

- Zachowuje kolejność i wymiary detali. Rozróżnia zgodny kierunek dwóch skosów
  (np. +45°/+45° lub 0°/0°) od różnych kierunków lub kątów (np. +45°/+40°
  i +45°/−45°). Pierwszy przypadek to kandydat na wspólne cięcie, nie potwierdzenie.
- Pozwala tymczasowo oznaczyć szew osobno dla każdej sztangi na przekroju
  patrząc od strony podawania. Ten wybór jest niezależny od wymagania szwu zapisanego
  w detalu i nie trafia do kartoteki.
- W formularzu pozycji **Szew detalu** można oznaczyć górną lub dolną krawędź
  na schemacie, klikając ją lub wybierając z listy. Domyślne „Bez znaczenia” nie
  narzuca wyboru. To wymaganie trafia do kalkulacji, podglądu i listy CSV
  (`seam_edge`), ale jeszcze nie zmienia kolejności ani ułożenia sztangi.
- W edytorze pozycji wybierz **Baza długości** dla danego detalu: po długiej lub
  krótkiej stronie, w osi albo „Nie określono”. Baza trafia do kalkulacji, podglądu
  oraz eksportu/importu listy cięć CSV (opcjonalna kolumna `length_datum`);
  starsze pozycje pozostają nieokreślone. Nie zmienia liczby milimetrów.
- Nie przelicza rozkroju ani rzazu pod skosy. Nie wyznacza pozycji osi, nie generuje
  komend, nie wpływa na stan magazynu i nie podłącza się do napędów.
- Przed etapem planowania pod konkretną piłę trzeba jednoznacznie ustalić bazę długości
  (np. długi bok / krótki bok / oś), stronę skosu osiągalną od strony podawania,
  szerokość profilu w płaszczyźnie cięcia i położenie szwu na gotowym detalu.
  Pozycje i zgodność konkretnego sterownika wymagają oddzielnej weryfikacji.
