## Raport C: implementacja

### Wstęp

System zaimplementowano w języku Python z użyciem biblioteki LangGraph i modelu LLM Gogole Gemini. Działanie LangGraph można opisać na przykładzie maszyny stanów: węzły, czyli fragmenty kodu, modyfikują wspólny stan, a krawędzie określają, który węzeł środowisko ma wykonać jako następny. Z tego powodu architektura różni się od opisanej w raporcie B. W zrealizowanym grafie nie ma osobnych agentów – ich zadania przejęły węzły, a zamiast przesyłania wiadomości użyto krawędzi grafu, wspólnego stanu i magazynu danych.

### Architektura systemu

#### Zastosowanie LangGraph

Wykorzystano następujące elementy biblioteki LangGraph:

- wspólny stan z danymi bieżącej sesji,
- krawędzie warunkowe do wyboru dalszej drogi,
- przerwania (`interrupt`) do oczekiwania na odpowiedź użytkownika,
- narzędzia (`ToolNode`), po które model sięga, gdy potrzebuje dodatkowych danych,
- magazyn danych (`store`) wspólny dla wielu sesji.

#### Podział na węzły

![Schemat grafu](./raport_c/graf.png)

_Schemat grafu. Linia przerywana oznacza narzędzia (`ToolNode`) wywoływane wewnątrz węzła._

| Węzeł              | Zadanie                                                                | Agent z raportu B                     |
| ------------------ | ---------------------------------------------------------------------- | ------------------------------------- |
| Zapis zmiany       | Zapisuje zmianę celu lub ograniczeń podane przez użytkownika.          | `CoordinatorAgent`                    |
| Akceptacja planu   | Przedstawia użytkownikowi gotowy plan i pyta o decyzję.                | `CoordinatorAgent`                    |
| Ocena treningu     | Porównuje trening z planem i ocenia odstępstwo.                        | `CoordinatorAgent`                    |
| Ankieta początkowa | Pyta użytkownika o dyscyplinę, poziom, dostępność i cel.               | `QuestionnaireAgent`                  |
| Dodatkowe pytania  | Przygotowuje pytania o brakujące informacje do zadania użytkownikowi.  | `QuestionnaireAgent`                  |
| Tworzenie planu    | Tworzy plan treningowy wraz z uzasadnieniem i źródłami.                | `PlannerAgent`, `SportKnowledgeAgent` |
| Zapis treningu     | Zamienia opis treningu na uporządkowany zapis.                         | `UserDataAgent`                       |

#### Dane w Store

| Dane                | Zawartość                                                                                                  | Kiedy są zapisywane                               |
| ------------------- | ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------- |
| Profil użytkownika  | Dyscyplina, poziom, liczba dni treningowych, cel i odpowiedzi na dodatkowe pytania.                        | Po wypełnieniu ankiety.                           |
| Zaakceptowane plany | Numer wersji, podsumowanie, lista treningów, uzasadnienie i źródła.                                        | Po akceptacji planu lub szkicu.                   |
| Uwagi               | Zmiany celów i ograniczeń, powody odrzucenia planu i opisy istotnych odstępstw.                            | Po zmianie, odrzuceniu planu lub ocenie treningu. |
| Treningi            | Data, rodzaj aktywności, podsumowanie, wyniki liczbowe, źródło danych, oryginalny opis i ocena odstępstwa. | Po zgłoszeniu treningu.                           |
| Baza wiedzy         | Tytuł i adres źródła, najważniejsze wnioski, temat wyszukiwania i dyscyplina.                              | Po wyszukiwaniu w internecie.                     |

Baza wiedzy jest wspólna dla całego systemu, pozostałe dane są osobne dla każdego użytkownika.

#### Mechanizm RAG

Do przechowywania wiedzy pozyskanej z internetu wykorzystano wspólną bazę LangGraph Store. Model planujący najpierw przeszukuje bazę narzędziem `search_knowledge`, a gdy zapisane informacje są niewystarczające, wykonuje nowe wyszukiwanie Google za pomocą narzędzia `search_web`. Wyszukiwanie realizuje model Gemini z wbudowaną funkcją Google Search. Nie pobiera całych stron; z metadanych odpowiedzi i cytowań wyodrębnia tytuł, adres źródła oraz wnioski wynikające z danego źródła.

Model sam formułuje zapytania i decyduje, które wyszukania są potrzebne. Wyniki mogą być zapisywane ponownie i wykorzystywane przez wszystkich użytkowników. Każdy wpis zawiera adres URL, tytuł, wnioski oraz informacje o temacie i dyscyplinie.

Embeddingi tworzy model `gemini-embedding-001`. Osobne embeddingi są generowane dla tytułu, wniosków, tematu i dyscypliny, a wyników wyszukiwania dokonuje się przez semantyczne porównanie zapytań z polami wpisów. Wyniki o zbyt niskim podobieństwie są odrzucane według konfigurowalnego progu. Stare wpisy są usuwane, a liczba przechowywanych źródeł jest ograniczana. Czasy retencji, rozmiar bazy, limit liczby wyników oraz zakres wyników wyszukiwania internetowego są konfigurowalne.

### Scenariusze działania

Każdy ze scenariuszy zaczyna się w jednakowy sposób: nowy użytkownik wypełnia ankietę o dyscyplinie sportowej, aktualnym swoim poziomie zaawansowania w tej dyscyplinie, liczbie dni treningowych i swoim celu treningowym, na podstawie której powstaje pierwszy plan. Użytkownik może też zgłosić zmianę, np. „mogę trenować tylko dwa razy w tygodniu”. Jest ona wtedy zapisywana jako uwaga, a poprzedni plan jest poprawiany.

#### Zgłoszenie treningu

Użytkownik opisuje odbyty trening lub wkleja informacje o nim pobrane z aplikacji treningowej. Trening jest zapisywany w uporządkowanej formie, a jeśli nie podano daty, przyjmowany jest czas zgłoszenia. Następnie porównuje się go z ostatnim zaakceptowanym planem, w razie potrzeby sprawdzając też starsze treningi.

| Sytuacja                                                                             | Działanie systemu                                |
| ------------------------------------------------------------------------------------ | ------------------------------------------------ |
| Brak zaakceptowanego planu                                                           | Trening jest zapisywany bez oceny.               |
| Brak odstępstwa lub małe, np. jeden krótszy trening                                  | Ocena jest zapisywana, plan pozostaje bez zmian. |
| Istotne odstępstwo (średnie lub duże), np. kontuzja lub seria opuszczonych treningów | Przyczyna jest zapisywana, plan jest poprawiany. |

#### Tworzenie i akceptacja planu

Jeśli brakuje informacji o użytkowniku, powstaje tylko szkic planu, a system zadaje dodatkowe pytania, np. o niedawne kontuzje użytkownika lub posiadany sprzęt. Użytkownik może odpowiedzieć lub od razu zaakceptować zaprezentowany szkic. Liczba rund pytań jest ograniczona (do konfigurowalnej ilości). Po przedyskutowaniu szkicu z użytkownikiem, powstaje gotowy plan z opisem przyjętych założeń. Gotowy plan można zaakceptować lub odrzucić z podaniem powodu, który jest uwzględniany w kolejnej wersji planu.

### Interfejs użytkownika

Zaimplementowano interfejs tekstowy w terminalu. Przy uruchomieniu można podać nazwę profilu, domyślnie jest to nazwa konta systemowego. Nowy użytkownik wypełnia ankietę, a powracający przechodzi od razu do menu. Trening można opisać własnymi słowami lub wkleić dane z aplikacji sportowej. Plan wyświetlany jest jako lista treningów w tygodniu z podsumowaniem, uzasadnieniem i źródłami.

Interfejs łączy się z serwerem LangGraph. Gdy potrzebna jest odpowiedź, graf zatrzymuje się i wysyła pytania, a po ich otrzymaniu wznawia pracę. Decyzje podejmuje graf, więc interfejs można zastąpić np. aplikacją webową. Przykładowy fragment ankiety i menu:

```text
What is your current level?
  1. Beginner
  2. Intermediate
  3. Advanced
> 1

What next?
  1. Tell me about a change in my goals or constraints
  2. Register a training
(empty line to quit) >
```

#### Przykładowe działanie systemu
Jak wspomniano, nowy użytkownik podczas pierwszej konfiguracji systemu podaje odpowiedzi na 4 główne pytania: rodzaj sportu, aktualny poziom zaawansowania w tym sporcie, ilość dni, które może poświęcić na trening w ciągu tygodnia oraz główny cel treningów. Na podstawie tych danych, system generuje szkic treningu oraz jego uzasadnienie. Następnie, system dopytuje, w zależności od sportu, o dodatkowe informacje, jak np. sprzęt treningowy, który użytkownik posiada, jego stan zdrowia fizycznego, oraz preferowane dni treningów. Po kolejnych rundach pytań system dopytuje o niekompletne informacje. W tym przypadku jest to dopytanie o wspomniany przez użytkownika uraz kolana. Na koniec, po przedstawieniu ostatecznego (po dopytaniu o szczegóły) szkicu planu, użytkownik pytany jest o akceptację planu.

![1](./raport_c/przyklady-dzialania/newuser-1.png)
_Przykład działania systemu - nowy użytkownik, konfiguracja wstępna._

![2](./raport_c/przyklady-dzialania/newuser-2.png)
_Utworzenie szkicu planu treningowego._

![3](./raport_c/przyklady-dzialania/newuser-3.png)
_Dopytywanie o szczegóły._

![4](./raport_c/przyklady-dzialania/newuser-4.png)
_Dopytywanie o szczegóły, c.d._

Dla użytkownika z już wykreowanym planem, dostępne są dwie opcje dalszego działania: zmiana celu lub ograniczeń trwningów (czasowych lub zdrowotnych) oraz zarejestrowanie odbytego treningu. Po podaniu nowego ograniczenia, system zadaje dodatkowe pytania (jeśli potrzebne) i przechodzi do generowania nowej wersji planu treningu z ich uwzględnieniem. Zmodyfikowany plan, jak poprzednio, użytkownik może zaakceptować lub odrzucić w celu jego ponownego wygenerowania.

![5](./raport_c/przyklady-dzialania/sprainedankleuser-1.png)
_Podanie ograniczenia w wykonywaniu treningów - zwichnięta kostka._

![6](./raport_c/przyklady-dzialania/sprainedankleuser-2.png)
_Dopytywanie o szczegóły ograniczenia w planie i generacja następnej wersji planu._

### Plany rozwoju

W kolejnych etapach planowana jest integracja z kalendarzem i aplikacjami sportowymi oraz utworzenie graficznego interfejsu użytkownika.
