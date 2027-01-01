#include <QDir>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalServer>
#include <QLocalSocket>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickItem>
#include <QQuickStyle>
#include <QQuickWindow>
#include <QRegularExpression>
#include <QTemporaryDir>
#include <QTcpServer>
#include <QTcpSocket>
#include <QAbstractItemModelTester>
#include <QSignalSpy>
#include <QBuffer>
#include <QImage>
#include <QtTest>

#include "hub.h"
#include "partytext.h"
#include "theme.h"
#include "translator.h"

namespace {

bool write(const QString &path, const QByteArray &contents) {
    QFile file(path);
    return file.open(QIODevice::WriteOnly) && file.write(contents) == contents.size();
}

int lines(const QString &path) {
    QFile file(path);
    return file.open(QIODevice::ReadOnly) ? file.readAll().count('\n') : 0;
}

// The window's item with this objectName. What a Repeater, ListView or Loader
// makes isn't a QObject child of the window, so findChild never finds it; walk
// the items instead. Popups aren't items: find those with findChild.
QQuickItem *item(QQuickItem *from, const QString &name) {
    for (auto *child : from->childItems()) {
        if (child->objectName() == name)
            return child;
        if (auto *found = item(child, name))
            return found;
    }
    return nullptr;
}

// A hyprctl that answers with response.json beside it and counts its calls.
QString fakeHyprctl(const QString &directory) {
    const QString command = directory + "/hyprctl";
    write(command, "#!/bin/bash\necho >> '" + directory.toUtf8() + "/calls'\ncat '" + directory.toUtf8()
                       + "/response.json'\n");
    QFile::setPermissions(command, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
    return command;
}

QJsonObject readCatalog(const QString &path) {
    QFile file(path);
    return file.open(QIODevice::ReadOnly) ? QJsonDocument::fromJson(file.readAll()).object() : QJsonObject();
}

// The placeholders in a text, sorted: %1 to %99, and the count (%n, %Ln).
QStringList placeholders(const QString &text) {
    static const QRegularExpression placeholder("%L?(?:[1-9][0-9]?|n)");
    QStringList found;
    for (auto it = placeholder.globalMatch(text); it.hasNext();)
        found << it.next().captured();
    found.sort();
    return found;
}

// Every text the sources hand to qsTr() or tr(), and whether a call passes it
// a count. It walks the code a token at a time, so a string never hides a
// comment or the other way round, C++'s adjacent literals join, and QML's
// single quotes count. A text that isn't a literal can't be in a catalog.
QMap<QString, bool> translatables(const QString &folder, QStringList *problems) {
    QMap<QString, bool> found;
    for (const QFileInfo &info : QDir(folder).entryInfoList({"*.qml", "*.js", "*.cpp", "*.h"}, QDir::Files)) {
        QFile file(info.filePath());
        if (!file.open(QIODevice::ReadOnly))
            continue;
        const QString code = QString::fromUtf8(file.readAll());
        qsizetype i = 0;
        auto literal = [&](QString *text) {
            const QChar quote = code[i++];
            for (; i < code.size() && code[i] != quote; ++i) {
                if (code[i] == '\\' && i + 1 < code.size()) {
                    const QChar escaped = code[++i];
                    const int digits = escaped == 'u' ? 4 : escaped == 'x' ? 2 : 0;
                    bool hex = false;
                    const ushort unit = code.mid(i + 1, digits).toUShort(&hex, 16);
                    if (digits && hex) {
                        *text += QChar(unit);
                        i += digits;
                    } else {
                        *text += escaped == 'n' ? QChar('\n') : escaped == 't' ? QChar('\t') : escaped;
                    }
                } else {
                    *text += code[i];
                }
            }
            ++i;
        };
        auto skipSpace = [&] {
            while (i < code.size() && code[i].isSpace())
                ++i;
        };
        while (i < code.size()) {
            const QChar c = code[i];
            if (code.mid(i, 2) == "//") {
                i = code.indexOf('\n', i);
                if (i < 0)
                    break;
            } else if (code.mid(i, 2) == "/*") {
                i = code.indexOf("*/", i + 2);
                if (i < 0)
                    break;
                i += 2;
            } else if (c == '"' || c == '\'') {
                QString skipped;
                literal(&skipped);
            } else if (c.isLetter() || c == '_') {
                const qsizetype start = i;
                while (i < code.size() && (code[i].isLetterOrNumber() || code[i] == '_'))
                    ++i;
                const QString word = code.mid(start, i - start);
                skipSpace();
                if ((word != "qsTr" && word != "tr") || i >= code.size() || code[i] != '(')
                    continue;
                ++i;
                skipSpace();
                if (i >= code.size() || (code[i] != '"' && code[i] != '\'')) {
                    *problems << info.fileName() + ": not a literal: " + code.mid(start, 40);
                    continue;
                }
                QString text;
                do {
                    literal(&text);
                    skipSpace();
                } while (i < code.size() && code[i] == '"');
                // The arguments after the text, to the call's closing parenthesis.
                int depth = 0, commas = 0;
                while (i < code.size()) {
                    const QChar d = code[i];
                    if (d == '"' || d == '\'') {
                        QString skipped;
                        literal(&skipped);
                        continue;
                    }
                    if (d == '(' || d == '[' || d == '{')
                        ++depth;
                    else if ((d == ')' || d == ']' || d == '}') && depth-- == 0)
                        break;
                    else if (d == ',' && depth == 0)
                        ++commas;
                    ++i;
                }
                found[text] = found.value(text) || commas >= 2;
            } else {
                ++i;
            }
        }
    }
    return found;
}

// A stand-in for the Party server with the parties of demo.json, so no test can reach a
// real one.
class FakeServer : public QTcpServer {
public:
    QJsonObject routes;              // "VERB path" answers with this
    QMap<QString, QByteArray> files;  // "VERB path" answers with these bytes
    QMap<QString, int> refuses;      // "VERB path" answers with this status
    QStringList calls;               // "VERB path body", without the reads
    int strangers = 0;               // requests without the token

    FakeServer() {
        QFile demo(QFINDTESTDATA("demo.json"));
        if (demo.open(QIODevice::ReadOnly))
            routes = QJsonDocument::fromJson(demo.readAll()).object();
        listen(QHostAddress::LocalHost);
        connect(this, &QTcpServer::newConnection, this, [this] {
            QTcpSocket *socket = nextPendingConnection();
            connect(socket, &QTcpSocket::readyRead, socket, [this, socket] {
                const QByteArray in = socket->property("in").toByteArray() + socket->readAll();
                socket->setProperty("in", in);
                const qsizetype split = in.indexOf("\r\n\r\n");
                static const QRegularExpression length("content-length: (\\d+)", QRegularExpression::CaseInsensitiveOption);
                static const QRegularExpression key("authorization: Bearer (\\S*)", QRegularExpression::CaseInsensitiveOption);
                const QString head = QString::fromUtf8(in.left(split));
                const QByteArray body = in.mid(split + 4);
                if (split < 0 || body.size() < length.match(head).captured(1).toInt())
                    return;
                socket->setProperty("in", QByteArray());
                const QString route = QString::fromUtf8(in.split(' ')[0] + " " + in.split(' ')[1]);
                const bool known = key.match(head).captured(1) == "s3cret";
                strangers += !known;
                if (!route.startsWith("GET"))
                    calls << (route + " " + QString::fromUtf8(body)).trimmed();
                const QJsonValue answer = routes.value(route);
                const int status = !known ? 401 : refuses.value(route, route.startsWith("GET") && answer.isUndefined() && !files.contains(route) ? 404 : 200);
                const QByteArray out = files.contains(route) ? files[route] : (answer.isArray() ? QJsonDocument(answer.toArray()) : QJsonDocument(answer.toObject())).toJson();
                socket->write("HTTP/1.1 " + QByteArray::number(status) + " X\r\nContent-Type: application/json\r\nContent-Length: "
                              + QByteArray::number(out.size()) + "\r\n\r\n" + out);
            });
        });
    }
    QString url() const { return QString("http://127.0.0.1:%1").arg(serverPort()); }
    QString config(const QTemporaryDir &dir) const {
        const QString file = dir.filePath("client.toml");
        write(file, "url = \"" + url().toUtf8() + "\"\ntoken = \"s3cret\"\n");
        return file;
    }
};

QStringList each(const QVariantList &rows, const QString &what) {
    QStringList out;
    for (const QVariant &row : rows)
        out << row.toMap()[what].toString();
    return out;
}

} // namespace

class PartyTests : public QObject {
    Q_OBJECT

private slots:
    void initTestCase() { QQuickStyle::setStyle("Material"); }

    void postsCannotFetchOrHide() {
        QCOMPARE(PartyText::safeMarkdown("a ![x](http://e/p.png) b"), QString("a [x](http://e/p.png) b"));
        QCOMPARE(PartyText::safeMarkdown("<img src=x> and `List<int>`"), QString("\\<img src=x> and `List<int>`"));
        QCOMPARE(PartyText::plain("**Done.** See [it](http://x)\n\n- one"), QString("Done. See it one"));
        QCOMPARE(PartyText::tweet(QString("One here. ") + QString(300, 'x')), QString("One here."));
        QCOMPARE(PartyText::tweet("Short."), QString("Short."));
    }

    void aConnectionIsKeptOnlyOnceItWorks() {
        QTemporaryDir dir;
        FakeServer server;
        const QString file = dir.filePath("party/client.toml");
        Hub hub(file);
        QVERIFY(!hub.connected());
        QSignalSpy problem(&hub, &Hub::problem);
        hub.connectTo(server.url(), "wrong");
        QTRY_COMPARE(problem.size(), 1);
        QVERIFY(!hub.connected());
        QVERIFY(!QFile::exists(file));
        hub.connectTo(server.url(), "a\"b"); // would break out of its quotes
        QCOMPARE(problem.size(), 2);
        hub.connectTo(server.url().mid(7) + "/", " s3cret ");
        QTRY_VERIFY(hub.connected() && !hub.connecting());
        QTRY_COMPARE(hub.projects()->count(), 3);
        QCOMPARE(QFile::permissions(file) & (QFile::ReadGroup | QFile::ReadOther), QFile::Permissions());
        // The command line tools' own settings in it stay, and a new token replaces the old.
        QVERIFY(write(file, "# mine\nurl = \"http://old\"\nname = \"x\"\ntoken = 'old'\n"));
        Hub again(file);
        again.connectTo(server.url(), "s3cret");
        QTRY_VERIFY(!again.connecting());
        QFile kept(file);
        QVERIFY(kept.open(QIODevice::ReadOnly));
        QCOMPARE(QString(kept.readAll()), QString("# mine\nurl = \"%1\"\nname = \"x\"\ntoken = \"s3cret\"\n").arg(server.url()));
    }

    void aRefusedTokenAsksForAnother() {
        QTemporaryDir dir;
        FakeServer server;
        const QString file = server.config(dir);
        write(file, "url = \"" + server.url().toUtf8() + "\"\ntoken = \"stale\"\n");
        Hub hub(file);
        QTRY_VERIFY(hub.refused());
        const int asked = server.strangers;
        hub.refresh();
        QTest::qWait(50);
        QCOMPARE(server.strangers, asked); // it doesn't keep knocking
        hub.connectTo(server.url(), "s3cret");
        QTRY_VERIFY(!hub.refused());
        QTRY_COMPARE(hub.parties()->count(), 6);
    }

    void partiesThatWaitForYouComeFirst() {
        QTemporaryDir dir;
        FakeServer server;
        Hub hub(server.config(dir));
        QTRY_COMPARE(hub.parties()->count(), 6);
        QCOMPARE(each(hub.parties()->rows(), "key"), (QStringList{"h0", "pt1", "h1", "pt2", "h2", "pt3"}));
        QCOMPARE(each(hub.parties()->rows(), "state"), (QStringList{"", "asks", "", "working", "", "done"}));
        QCOMPARE(hub.waiting(), 1);
        // Agents at work first.
        QTRY_COMPARE(each(hub.agents()->rows(), "title"), (QStringList{"Ada", "Max"}));
        hub.openAgent("a1");
        QTRY_COMPARE(hub.agent()["skills"].toList().size(), 1);
        hub.setShown(true);
        hub.openProject("p1");
        QTRY_COMPARE(hub.project()["requests"].toStringList(), QStringList{"Which icon do you like?"});
        QCOMPARE(each(hub.project()["parties"].toList(), "key"), (QStringList{"pt1", "pt3"}));
    }

    void aPartysFeedReadsFromWhatMatters() {
        QTemporaryDir dir;
        FakeServer server;
        Hub hub(server.config(dir));
        hub.openParty("pt1");
        QTRY_COMPARE(each(hub.feed()->rows(), "key"), (QStringList{"q4", "u3", "t3", "t5", "u2", "t2"}));
        const QVariantList rows = hub.feed()->rows();
        QVERIFY(rows[1].toMap()["pinned"].toBool());
        QCOMPARE(rows[2].toMap()["text"].toString(), QString("Load the icons after the first screen. Timing ten cold starts with the old build first."));
        QCOMPARE(rows[5].toMap()["who"].toString(), QString("Researcher 1"));
        QCOMPARE(hub.party()["done"].toInt(), 1);
        QCOMPARE(hub.party()["total"].toInt(), 3);
        QCOMPARE(each(hub.crew(), "name"), (QStringList{"Engineer 1", "Researcher 1", "Verifier 1", "Max"}));
        hub.openThread(3);
        QTRY_COMPARE(each(hub.talk()->rows(), "kind"), (QStringList{"post", "result", "flag", "comment"}));
    }

    void whatIsDoneToAPartyReachesIt() {
        QTemporaryDir dir;
        FakeServer server;
        Hub hub(server.config(dir));
        QTRY_COMPARE(hub.parties()->count(), 6);
        hub.openParty("pt1");
        QTRY_VERIFY(hub.feed()->count());
        hub.comment(4, "Keep the spinner");
        QTRY_COMPARE(server.calls.size(), 1);
        hub.tellCoordinator(" Hurry ");
        QTRY_COMPARE(server.calls.size(), 2);
        hub.extend("And the cost");
        QTRY_COMPARE(server.calls.size(), 3);
        hub.setMaxAgents(8);
        QTRY_COMPARE(server.calls.size(), 4);
        hub.stop();
        QTRY_COMPARE(server.calls.size(), 5);
        hub.stopAgent("m2");
        QTRY_COMPARE(server.calls, (QStringList{R"(POST /parties/pt1/threads/4/comments {"body":"Keep the spinner"})", R"(POST /chats/c_coord/messages {"text":"Hurry"})",
                                                R"(POST /parties/pt1/extend {"text":"And the cost"})", R"(PATCH /parties/pt1 {"max_agents":8})",
                                                "POST /parties/pt1/stop {}", "POST /parties/pt1/agents/m2/stop {}"}));
        // What doesn't go is said, and the words come back.
        QSignalSpy problem(&hub, &Hub::problem), back(&hub, &Hub::notSent);
        server.refuses["POST /parties/pt1/threads/4/comments"] = 409;
        server.routes["POST /parties/pt1/threads/4/comments"] = QJsonObject{{"detail", "that thread is closed"}};
        hub.comment(4, "Too late");
        QTRY_COMPARE(back.size(), 1);
        QCOMPARE(back[0][2].toString(), QString("Too late"));
        QCOMPARE(problem[0][0].toString(), QString("that thread is closed"));
        // Deleting closes it, and says what was left behind.
        QSignalSpy kept(&hub, &Hub::kept);
        server.routes["DELETE /parties/pt1"] = QJsonObject{{"kept", QJsonArray{"/home/me/lantern-e1"}}};
        hub.removeParty();
        QTRY_COMPARE(kept.size(), 1);
        QCOMPARE(hub.partyId(), QString());
    }

    void aPartyIsThrownOnce() {
        QTemporaryDir dir;
        FakeServer server;
        Hub hub(server.config(dir));
        QTRY_COMPARE(hub.agents()->count(), 2);
        hub.readDefaults();
        QTRY_COMPARE(hub.usualAgents(), 6);
        QCOMPARE(hub.crewFor(""), QStringList{"a2"});   // the last party's, without the one who retired
        QCOMPARE(hub.crewFor("p1"), QStringList{"a1"}); // pinned there
        server.routes["POST /parties"] = QJsonObject{{"id", "pt9"}};
        QSignalSpy thrown(&hub, &Hub::thrown);
        hub.throwParty(" Do it ", "p1", {"a1"}, 3);
        hub.throwParty(" Do it ", "p1", {"a1"}, 3);
        QTRY_COMPARE(thrown.size(), 1);
        QCOMPARE(server.calls, QStringList{R"(POST /parties {"crew":["a1"],"goal":"Do it","max_agents":3,"project_id":"p1"})"});
    }

    void themeFallsBack() {
        QTemporaryDir dir;
        Theme theme(dir.path());
        QCOMPARE(theme.accent(), QColor("#FFD60A"));
        QCOMPARE(theme.accentForeground(), QColor("black"));
        QVERIFY(!theme.light());
        QCOMPARE(theme.radius(), 0);
    }

    void themeReadsThePalette() {
        QTemporaryDir dir;
        QVERIFY(QDir(dir.path()).mkpath("theme"));
        QVERIFY(write(dir.path() + "/theme/colors.toml", "mode = \"light\"\n"
                                                         "theme_type = \"dark\"\n"
                                                         "accent = \"#112233\"\n"
                                                         "bg = #fafafa # paper\n"
                                                         "foreground = '#202020'\n"
                                                         "color1 = \"#aa0000\"\n"));

        Theme theme(dir.path());
        QCOMPARE(theme.accent(), QColor("#112233"));
        QCOMPARE(theme.accentForeground(), QColor("white"));
        QCOMPARE(theme.background(), QColor("#fafafa"));
        QCOMPARE(theme.foreground(), QColor("#202020"));
        QCOMPARE(theme.colors().value("red").value<QColor>(), QColor("#aa0000"));
        QVERIFY(theme.light());
    }

    void themeAsksHyprlandAgainOnlyWhenItReloads() {
        // The fake Hyprland lives outside the theme directory, whose changes
        // the Theme also follows.
        QTemporaryDir dir, hypr;
        const QString command = fakeHyprctl(hypr.path());
        QVERIFY(write(hypr.filePath("response.json"), "{\"int\":4}"));
        QLocalServer events;
        QVERIFY(events.listen(hypr.filePath("events.sock")));

        // Once on start, and once more when the event socket connects.
        Theme theme(dir.path(), nullptr, command, events.fullServerName());
        QTRY_VERIFY(events.hasPendingConnections());
        QLocalSocket *hyprland = events.nextPendingConnection();
        QTRY_COMPARE(lines(hypr.filePath("calls")), 2);
        QTRY_COMPARE(theme.radius(), 4);

        QVERIFY(write(hypr.filePath("response.json"), "{\"int\":10}"));
        QTest::qWait(300);
        QCOMPARE(lines(hypr.filePath("calls")), 2);
        // Events arrive in pieces; only a whole configreloaded line counts.
        hyprland->write("activewindow>>kitty,~\nconfigrel");
        hyprland->flush();
        QTest::qWait(100);
        QCOMPARE(lines(hypr.filePath("calls")), 2);
        hyprland->write("oaded>>\n");
        QTRY_COMPARE(theme.radius(), 10);
        QCOMPARE(lines(hypr.filePath("calls")), 3);
    }

    void themeReachesHyprlandOnceItListens() {
        QTemporaryDir dir, hypr;
        const QString command = fakeHyprctl(hypr.path());
        QVERIFY(write(hypr.filePath("response.json"), "{\"int\":4}"));
        Theme theme(dir.path(), nullptr, command, hypr.filePath("events.sock"));
        QTRY_COMPARE(theme.radius(), 4);

        QVERIFY(write(hypr.filePath("response.json"), "{\"int\":8}"));
        QLocalServer events;
        QVERIFY(events.listen(hypr.filePath("events.sock")));
        QTRY_VERIFY_WITH_TIMEOUT(events.hasPendingConnections(), 5000);
        QTRY_COMPARE(theme.radius(), 8);
    }

    void translatorFallsBackToEnglish() {
        QTemporaryDir dir;
        Translator translator(dir.path() + "/language", dir.path());
        QCOMPARE(translator.language(), QString("en"));
        QVERIFY(translator.translate("Main", "Save").isNull());
    }

    void translatorFollowsTheLanguageFile() {
        QTemporaryDir dir;
        QVERIFY(write(dir.path() + "/language", "pt-BR\n"));
        QVERIFY(write(dir.path() + "/pt.json", R"({"Save": "Guardar", "Open": "Abrir"})"));
        QVERIFY(write(dir.path() + "/pt-BR.json", R"({"Save": "Salvar"})"));

        Translator translator(dir.path() + "/language", dir.path());
        QCOMPARE(translator.language(), QString("pt-BR"));
        QCOMPARE(translator.translate("Main", "Save"), QString("Salvar"));
        QCOMPARE(translator.translate("Main", "Open"), QString("Abrir"));
        QVERIFY(translator.translate("Main", "Quit").isNull());
    }

    void translatorSeesAFirstPick() {
        // Before the first pick there is no ~/.config/omarchy to watch.
        QTemporaryDir dir;
        QVERIFY(write(dir.path() + "/da.json", R"({"Save": "Gem"})"));
        Translator translator(dir.path() + "/omarchy/language", dir.path());
        QVERIFY(QDir(dir.path()).mkpath("omarchy"));
        QVERIFY(write(dir.path() + "/omarchy/language", "da\n"));
        QTRY_COMPARE(translator.translate("Main", "Save"), QString("Gem"));
    }

    void translatorPicksPluralForms() {
        QTemporaryDir dir;
        QVERIFY(write(dir.path() + "/language", "ru\n"));
        QVERIFY(write(dir.path() + "/en.json", R"({"%n clips": {"one": "%n clip", "other": "%n clips"},
                                                   "%n files": {"one": "%n file", "other": "%n files"}})"));
        QVERIFY(write(dir.path() + "/ru.json", R"({"%n clips": {"one": "%n клип", "few": "%n клипа", "many": "%n клипов", "other": "%n клипа"}})"));

        Translator translator(dir.path() + "/language", dir.path());
        QCOMPARE(translator.translate("Main", "%n clips", nullptr, 21), QString("%n клип"));
        QCOMPARE(translator.translate("Main", "%n clips", nullptr, 22), QString("%n клипа"));
        QCOMPARE(translator.translate("Main", "%n clips", nullptr, 25), QString("%n клипов"));
        // An untranslated counted string falls back to English, with English rules.
        QCOMPARE(translator.translate("Main", "%n files", nullptr, 21), QString("%n files"));
    }

    void englishCatalogListsEveryString() {
        // en.json is what translators work from: every text the sources
        // translate is in it, as itself or, when counted, as its English
        // plural forms, and nothing else is.
        const QString sources = QFileInfo(QFINDTESTDATA("../src/Main.qml")).absolutePath();
        QStringList problems;
        const QMap<QString, bool> used = translatables(sources, &problems);
        const QJsonObject english = readCatalog(sources + "/i18n/en.json");
        for (auto it = used.begin(); it != used.end(); ++it) {
            const QJsonValue value = english.value(it.key());
            if (value.isUndefined())
                problems << "missing from en.json: " + it.key();
            else if (it.value() && (value.toObject().keys() != QStringList{"one", "other"}
                                    || value.toObject().value("other").toString() != it.key()))
                problems << "counted, so needs its one and other forms: " + it.key();
            else if (!it.value() && value.toString() != it.key())
                problems << "should be itself: " + it.key();
        }
        for (const QString &key : english.keys())
            if (!used.contains(key))
                problems << "in en.json but no source translates it: " + key;
        QVERIFY2(problems.isEmpty(), qPrintable(problems.join('\n')));
    }

    void catalogsMatchTheEnglishOne() {
        // A catalog may lack a string (it shows in English meanwhile), but what
        // it has translates something in en.json, with the same placeholders,
        // and a counted string has every form its language uses.
        const QString folder = QFileInfo(QFINDTESTDATA("../src/i18n/en.json")).absolutePath();
        const QJsonObject english = readCatalog(folder + "/en.json");
        QStringList problems;
        for (const QFileInfo &file : QDir(folder).entryInfoList({"*.json"}, QDir::Files)) {
            const QString code = file.completeBaseName();
            const QJsonObject catalog = readCatalog(file.filePath());
            if (catalog.isEmpty())
                problems << code + ": not a JSON object, or empty";
            // Some languages reach a form only at a million ("many" in French).
            QSet<QString> categories{"other", Translator::pluralCategory(code, 1000000)};
            for (long long n = 0; n <= 1000; ++n)
                categories << Translator::pluralCategory(code, n);
            for (auto it = catalog.begin(); it != catalog.end(); ++it) {
                const QString where = code + ": " + it.key() + ": ";
                const QJsonValue source = english.value(it.key());
                if (source.isUndefined()) {
                    problems << where + "not in en.json";
                } else if (source.isString()) {
                    if (!it.value().isString() || it.value().toString().isEmpty())
                        problems << where + "needs a translation";
                    else if (placeholders(it.value().toString()) != placeholders(it.key()))
                        problems << where + "has other placeholders than the English";
                } else {
                    const QJsonObject forms = it.value().toObject();
                    const QStringList wanted = placeholders(source.toObject().value("other").toString());
                    for (const QString &category : categories)
                        if (forms.value(category).toString().isEmpty())
                            problems << where + "needs its " + category + " form";
                    // A form other than "other" may say its number in words.
                    for (auto form = forms.begin(); form != forms.end(); ++form) {
                        const QStringList has = placeholders(form.value().toString());
                        QStringList needed = wanted;
                        if (form.key() != "other")
                            needed.removeIf([&](const QString &p) { return p.endsWith('n') && !has.contains(p); });
                        if (has != needed)
                            problems << where + form.key() + " has other placeholders than the English";
                    }
                }
            }
        }
        QVERIFY2(problems.isEmpty(), qPrintable(problems.join('\n')));
    }

    void projectsShowTheirIcons() {
        QTemporaryDir dir;
        FakeServer server;
        const auto picture = [](const QColor &colour) {
            QImage image(64, 64, QImage::Format_RGB32);
            image.fill(colour);
            QByteArray out;
            QBuffer buffer(&out);
            image.save(&buffer, "PNG");
            return out;
        };
        const auto version = [&](int at, const QString &value) {
            QJsonArray all = server.routes["GET /projects"].toArray();
            QJsonObject p = all[at].toObject();
            p["icon"] = value;
            all[at] = p;
            server.routes["GET /projects"] = all;
        };
        version(0, "v1");
        version(1, "broken");
        server.files["GET /projects/p1/icon?size=128"] = picture(Qt::red);
        server.files["GET /projects/p2/icon?size=128"] = "not a picture";
        const QString folder = dir.filePath("icons");
        const auto iconOf = [](RowsModel *rows, const QString &key) {
            for (const QVariant &row : rows->rows())
                if (row.toMap()["key"] == key)
                    return QUrl(row.toMap()["icon"].toString()).toLocalFile();
            return QString("no row");
        };
        {
            Hub hub(server.config(dir), folder);
            QTRY_VERIFY(iconOf(hub.projects(), "p1").startsWith(folder));
            QCOMPARE(QImage(iconOf(hub.projects(), "p1")).pixelColor(5, 5), QColor(Qt::red));
            QTRY_COMPARE(iconOf(hub.parties(), "pt1"), iconOf(hub.projects(), "p1")); // a party has its project's
            QCOMPARE(iconOf(hub.projects(), "p2"), QString());
        }
        // Kept for the next start, and fetched again once it has changed.
        server.files["GET /projects/p1/icon?size=128"] = picture(Qt::blue);
        {
            Hub hub(server.config(dir), folder);
            QTRY_VERIFY(!iconOf(hub.projects(), "p1").isEmpty() && iconOf(hub.projects(), "p1") != "no row");
            QCOMPARE(QImage(iconOf(hub.projects(), "p1")).pixelColor(5, 5), QColor(Qt::red));
        }
        version(0, "v2");
        Hub hub(server.config(dir), folder);
        QTRY_COMPARE(QImage(iconOf(hub.projects(), "p1")).pixelColor(5, 5), QColor(Qt::blue));
        QCOMPARE(QDir(folder).entryList(QDir::Files).size(), 1);
        QCOMPARE(server.strangers, 0);
    }

    void windowLoadsAndAnswersTheKeyboard() {
        // A temp language and theme, so the test never depends on the desktop's.
        QTemporaryDir dir;
        Translator translator(dir.path() + "/language");
        QCoreApplication::installTranslator(&translator);
        Theme theme(dir.path());
        FakeServer server;
        Hub hub(dir.filePath("client.toml"));

        QQmlApplicationEngine engine;
        QStringList warnings;
        connect(&engine, &QQmlEngine::warnings, this, [&](const QList<QQmlError> &errors) {
            for (const auto &error : errors)
                warnings << error.toString();
        });
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("hub", &hub);
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY2(!engine.rootObjects().isEmpty(), qPrintable(warnings.join('\n')));
        auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().first());
        QVERIFY(window);
        QVERIFY(QTest::qWaitForWindowExposed(window));
        window->requestActivate();
        QVERIFY(QTest::qWaitForWindowActive(window));
        const auto find = [&](const QString &name) { return item(window->contentItem(), name); };
        const auto click = [&](const QString &name) {
            auto *it = find(name);
            QVERIFY2(it, qPrintable(name));
            QTest::mouseClick(window, Qt::LeftButton, {}, it->mapToScene({qMin(60.0, it->width() / 2), qMin(16.0, it->height() / 2)}).toPoint());
        };
        const auto type = [&](const QString &words) {
            for (const QChar c : words)
                QTest::keyClick(window, c.toLatin1());
        };

        // It asks where the server is, with the address first.
        QTRY_VERIFY(find("address") && find("address")->hasActiveFocus());
        find("address")->setProperty("text", server.url());
        find("token")->forceActiveFocus();
        type("s3cret");
        QTest::keyClick(window, Qt::Key_Return);
        QTRY_COMPARE(hub.parties()->count(), 6);
        QTRY_VERIFY(!find("address"));

        // A party is opened and its question answered with one of its choices.
        QTRY_VERIFY(find("row-pt1"));
        QTest::qWait(50);
        click("row-pt1");
        QTRY_VERIFY(find("option-Show grey boxes"));
        QCOMPARE(find("heading")->property("text").toString(), QString("Make the app start faster"));
        QTest::qWait(50);
        click("option-Show grey boxes");
        QTRY_COMPARE(server.calls, QStringList{R"(POST /parties/pt1/threads/4/comments {"body":"Show grey boxes"})"});
        // Words for the coordinator stay there while a thread is read.
        auto *box = find("boxArea");
        QVERIFY(box);
        box->forceActiveFocus();
        type("hurry");
        hub.refresh();
        emit hub.partyChanged();
        click("crew-m2");
        QTRY_COMPARE(hub.threadId(), 3);
        QCOMPARE(box->property("text").toString(), QString());
        type("nice");
        QTest::keyClick(window, Qt::Key_Return);
        QTRY_COMPARE(server.calls.last(), QString(R"(POST /parties/pt1/threads/3/comments {"body":"nice"})"));
        QTest::keyClick(window, Qt::Key_Escape);
        QCOMPARE(hub.threadId(), 0);
        QCOMPARE(box->property("text").toString(), QString("hurry"));
        // Stopping asks first.
        auto *ask = window->findChild<QObject *>("ask");
        const int before = server.calls.size();
        QTest::keyClick(window, Qt::Key_Period, Qt::ControlModifier);
        QTRY_VERIFY(ask->property("opened").toBool());
        QCOMPARE(server.calls.size(), before);
        QTest::keyClick(window, Qt::Key_Return);
        QTRY_COMPARE(server.calls.last(), QString("POST /parties/pt1/stop {}"));
        QTRY_VERIFY(!ask->property("visible").toBool());

        // The other pages, by key and by click.
        QTest::keyClick(window, Qt::Key_2, Qt::ControlModifier);
        QTRY_VERIFY(find("row-a1"));
        QTest::qWait(50);
        click("row-a1");
        QTRY_COMPARE(find("agentName")->property("text").toString(), QString("Max"));
        click("tab-projects");
        QTRY_VERIFY(find("row-p1"));
        QTest::qWait(50);
        click("row-p1");
        QTRY_COMPARE(find("projectName")->property("text").toString(), QString("Lantern"));

        // A party thrown from a project is for that project, with who is pinned to it.
        server.routes["POST /parties"] = QJsonObject{{"id", "pt2"}};
        server.routes["GET /parties/pt2"] = server.routes["GET /parties/pt1"];
        auto *sheet = window->findChild<QObject *>("throwSheet");
        click("throwHere");
        QTRY_VERIFY(sheet->property("opened").toBool());
        QTRY_COMPARE(sheet->property("atOnce").toInt(), 6);
        QCOMPARE(window->findChild<QObject *>("where")->property("currentText").toString(), QString("Lantern"));
        type("go");
        QTest::keyClick(window, Qt::Key_Return, Qt::ControlModifier);
        QTRY_COMPARE(server.calls.last(), QString(R"(POST /parties {"crew":["a1"],"goal":"go","max_agents":6,"project_id":"p1"})"));
        QTRY_COMPARE(hub.partyId(), QString("pt2"));
        QCOMPARE(window->property("page").toString(), QString("parties"));
        QTRY_VERIFY(!sheet->property("visible").toBool());
        for (const char *dialog : {"extend", "help"}) {
            auto *popup = window->findChild<QObject *>(dialog);
            QMetaObject::invokeMethod(popup, "open");
            QTRY_VERIFY(popup->property("opened").toBool());
            QTest::keyClick(window, Qt::Key_Escape);
            QTRY_VERIFY(!popup->property("visible").toBool());
        }
        auto *help = window->findChild<QObject *>("help");
        QTest::keyClick(window, Qt::Key_F1);
        QTRY_VERIFY(help->property("opened").toBool());
        QTest::keyClick(window, Qt::Key_F1);
        QTRY_VERIFY(!help->property("visible").toBool());
        QCOMPARE(server.strangers, 0);
        QVERIFY2(warnings.isEmpty(), qPrintable(warnings.join('\n')));
    }
};

QTEST_MAIN(PartyTests)
#include "party_tests.moc"
