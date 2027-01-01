#include "hub.h"

#include <QCryptographicHash>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QImage>
#include <QJsonDocument>
#include <QNetworkReply>
#include <QRegularExpression>
#include <QSaveFile>
#include <QStandardPaths>

#include "partytext.h"

namespace {

QString segment(const QString &text) { return QString::fromLatin1(QUrl::toPercentEncoding(text)); }

// A `key = "value"` line of client.toml, whose strings Party writes plainly.
QRegularExpression setting(const QString &key) {
    return QRegularExpression("^\\s*" + key + "\\s*=\\s*[\"']([^\"']*)[\"'].*$", QRegularExpression::MultilineOption);
}

QJsonObject withId(const QJsonArray &all, const QString &id) {
    for (const auto &value : all)
        if (value.toObject()["id"].toString() == id)
            return value.toObject();
    return {};
}

QVariantMap job(const QJsonObject &j) {
    return {{"party", j["party_id"].toString()}, {"partyTitle", j["party_title"].toString()},
            {"title", j["title"].toString()}, {"status", j["status"].toString()}};
}

} // namespace

QString Hub::defaultConfig() {
    const QString other = qEnvironmentVariable("PARTY_CLIENT_CONFIG");
    return !other.isEmpty() ? other : QStandardPaths::writableLocation(QStandardPaths::GenericConfigLocation) + "/party/client.toml";
}

QString Hub::defaultIcons() {
    return QStandardPaths::writableLocation(QStandardPaths::GenericCacheLocation) + "/party/icons";
}

Hub::Hub(const QString &config, const QString &icons, QObject *parent) : QObject(parent), m_config(config), m_icons(icons) {
    if (QFile file(m_config); file.open(QIODevice::ReadOnly)) {
        const QString text = QString::fromUtf8(file.readAll());
        m_url = QUrl(setting("url").match(text).captured(1));
        m_token = setting("token").match(text).captured(1);
    }
    m_timer.setSingleShot(true);
    connect(&m_timer, &QTimer::timeout, this, &Hub::refresh);
    m_timer.start(0);
}

bool Hub::keep() const {
    QString text;
    if (QFile file(m_config); file.open(QIODevice::ReadOnly))
        text = QString::fromUtf8(file.readAll());
    // Only these two change: whatever else is in the file stays.
    for (const auto &[key, value] : {std::pair{QString("url"), m_url.toString()}, std::pair{QString("token"), m_token}}) {
        const QString line = key + " = \"" + value + '"';
        if (const auto found = setting(key).match(text); found.hasMatch())
            text.replace(found.capturedStart(), found.capturedLength(), line);
        else
            text.prepend(line + '\n');
    }
    QDir().mkpath(QFileInfo(m_config).path());
    QSaveFile file(m_config);
    file.setDirectWriteFallback(false);
    if (!file.open(QIODevice::WriteOnly))
        return false;
    // It holds the token.
    file.setPermissions(QFile::ReadOwner | QFile::WriteOwner);
    file.write(text.toUtf8());
    return file.commit();
}

// ---- asking the server

void Hub::call(const QByteArray &verb, const QString &path, const QJsonObject &body, const Done &done) {
    QNetworkRequest request(QUrl(m_url.toString(QUrl::StripTrailingSlash) + path));
    request.setTransferTimeout(30000);
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    request.setRawHeader("Authorization", "Bearer " + m_token.toUtf8());
    // The token is for this server alone.
    request.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::ManualRedirectPolicy);
    QNetworkReply *reply = m_network.sendCustomRequest(
        request, verb, verb == "GET" || verb == "DELETE" ? QByteArray() : QJsonDocument(body).toJson(QJsonDocument::Compact));
    connect(reply, &QNetworkReply::finished, this, [reply, done] {
        reply->deleteLater();
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        // An answer cut off half way is no answer.
        const bool whole = reply->error() == QNetworkReply::NoError || status >= 400;
        done(whole ? status : 0, QJsonDocument::fromJson(reply->readAll()));
    });
}

void Hub::read(const QString &path, const std::function<void(const QJsonDocument &)> &done) {
    if (!connected() || m_refused || m_reading.contains(path))
        return;
    m_reading << path;
    call("GET", path, {}, [this, path, done, token = m_token](int status, const QJsonDocument &answer) {
        m_reading.remove(path);
        if (token != m_token)
            return;
        setOffline(!status || status >= 500);
        if (status == 401 && !m_refused) {
            m_refused = true;
            emit connectionChanged();
        }
        if (status == 200)
            done(answer);
    });
}

QString Hub::why(int status, const QJsonDocument &answer) const {
    const QString detail = answer["detail"].toString();
    return !status ? tr("The Party server didn't answer, so that may not have happened.")
         : detail.isEmpty() ? tr("The Party server answered with error %1.").arg(status) : detail;
}

void Hub::setOffline(bool offline) {
    if (offline == m_offline)
        return;
    m_offline = offline;
    emit offlineChanged();
}

void Hub::setShown(bool shown) {
    if (shown == m_shown)
        return;
    m_shown = shown;
    emit shownChanged();
    if (shown)
        refresh();
    else
        schedule();
}

void Hub::connectTo(const QString &server, const QString &token) {
    QString address = server.trimmed();
    while (address.endsWith('/'))
        address.chop(1);
    if (!address.contains("://"))
        address.prepend("http://");
    const QUrl url(address, QUrl::StrictMode);
    const QString key = token.trimmed();
    // Neither may end the quotes it is kept in.
    static const QRegularExpression plainKey("^[!#-&(-\\[\\]-~]+$");
    if (m_connecting || !url.isValid() || url.host().isEmpty() || !plainKey.match(key).hasMatch()) {
        if (!m_connecting)
            emit problem(tr("That isn't a server address and a token."));
        return;
    }
    const QUrl oldUrl = m_url;
    const QString oldToken = m_token;
    m_url = url.adjusted(QUrl::StripTrailingSlash | QUrl::RemoveUserInfo | QUrl::RemoveQuery | QUrl::RemoveFragment);
    m_token = key;
    m_connecting = true;
    emit connectionChanged();
    call("GET", "/projects", {}, [this, oldUrl, oldToken](int status, const QJsonDocument &answer) {
        m_connecting = false;
        if (status == 200 && answer.isArray()) {
            m_refused = false;
            if (!keep())
                emit problem(tr("Connected, but the address and token could not be saved."));
        } else {
            m_url = oldUrl;
            m_token = oldToken;
            emit problem(status == 401 ? tr("The server didn't accept that token.")
                                       : status ? why(status, answer) : tr("Nothing answered at that address."));
        }
        emit connectionChanged();
        refresh();
    });
}

void Hub::schedule() { m_timer.start(m_shown ? 5000 : 30000); }

void Hub::refresh() {
    schedule();
    if (!connected() || m_connecting)
        return;
    readParties();
    // These change slowly.
    if (m_tick++ % 3 == 0 || m_projects.isEmpty()) {
        read("/projects", [this](const QJsonDocument &answer) {
            m_projects = answer.array();
            drawProjects();
            drawParties();
            readIcons();
        });
        read("/roster", [this](const QJsonDocument &answer) {
            m_roster = answer.array();
            drawAgents();
        });
    }
    // The server has posts written up while somebody looks, so nobody looks from behind.
    if (m_shown) {
        readParty();
        readThread();
        readProject();
    }
}

// ---- the lists

void Hub::readParties() {
    read("/parties", [this](const QJsonDocument &answer) {
        m_parties = answer.array();
        drawParties();
        m_loaded = true;
        emit loadedChanged();
        emit projectChanged(); // it lists its parties
    });
}

void Hub::drawParties() {
    QVariantList rows = PartyText::partyRows(m_parties);
    for (QVariant &row : rows) {
        QVariantMap r = row.toMap();
        const QJsonObject p = withId(m_projects, r["projectId"].toString());
        r["color"] = p["color"].toString();
        r["icon"] = icon(p);
        row = r;
    }
    m_partyRows.setRows(rows);
}

// ---- icons

// The name changes with the icon, so one that was replaced is fetched again.
QString Hub::iconFile(const QJsonObject &project) const {
    const QString version = project["icon"].toString();
    if (m_icons.isEmpty() || version.isEmpty())
        return {};
    const auto name = [](const QString &text) { return QString::fromLatin1(QCryptographicHash::hash(text.toUtf8(), QCryptographicHash::Sha1).toHex().left(16)); };
    return m_icons + '/' + name(m_url.toString() + ' ' + project["id"].toString()) + '-' + name(version);
}

QString Hub::icon(const QJsonObject &project) const {
    const QString file = iconFile(project);
    return !file.isEmpty() && QFile::exists(file) ? QUrl::fromLocalFile(file).toString() : QString();
}

void Hub::readIcons() {
    for (const auto &value : std::as_const(m_projects)) {
        const QString file = iconFile(value.toObject());
        if (file.isEmpty() || m_iconsAsked.contains(file) || QFile::exists(file))
            continue;
        m_iconsAsked << file;
        QNetworkRequest request(QUrl(m_url.toString(QUrl::StripTrailingSlash) + "/projects/" + segment(value.toObject()["id"].toString()) + "/icon?size=128"));
        request.setTransferTimeout(30000);
        request.setRawHeader("Authorization", "Bearer " + m_token.toUtf8());
        request.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::ManualRedirectPolicy);
        QNetworkReply *reply = m_network.get(request);
        connect(reply, &QNetworkReply::finished, this, [this, reply, file] {
            reply->deleteLater();
            const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
            if (reply->error() != QNetworkReply::NoError || status != 200) {
                // Refused, it is refused again; unanswered, it may be there next time.
                if (!status || status >= 500)
                    m_iconsAsked.remove(file);
                return;
            }
            const QByteArray picture = reply->readAll();
            if (QImage::fromData(picture).isNull())
                return;
            QDir().mkpath(m_icons);
            // The one it takes the place of goes.
            QDir folder(m_icons);
            for (const QString &old : folder.entryList({QFileInfo(file).fileName().section('-', 0, 0) + "-*"}, QDir::Files))
                folder.remove(old);
            QSaveFile kept(file);
            if (!kept.open(QIODevice::WriteOnly))
                return;
            kept.write(picture);
            if (!kept.commit())
                return;
            drawProjects();
            drawParties();
        });
    }
}

int Hub::waiting() const {
    int n = 0;
    for (const auto &p : m_parties)
        n += PartyText::waitsForYou(p.toObject());
    return n;
}

void Hub::drawProjects() {
    QVariantList rows;
    for (const auto &value : std::as_const(m_projects)) {
        const QJsonObject p = value.toObject();
        rows << QVariantMap{{"key", p["id"].toString()}, {"title", p["name"].toString()}, {"color", p["color"].toString()},
                            {"level", p["level"].toInt()}, {"busy", p["busy"].toBool() || p["working"].toInt() > 0},
                            {"waiting", p["needs_you"].toBool()}, {"missing", p["missing"].toBool()}, {"path", p["path"].toString()},
                            {"at", p["last_active"].toDouble()}, {"icon", icon(p)}};
    }
    m_projectRows.setRows(rows);
    emit projectChanged();
}

void Hub::drawAgents() {
    QVariantList rows;
    // Those at work first, otherwise as the server has them: by level.
    for (const bool working : {true, false})
        for (const auto &value : std::as_const(m_roster)) {
            const QJsonObject a = value.toObject();
            if (a["working"].toBool() != working)
                continue;
            const QJsonArray now = a["now"].toArray();
            rows << QVariantMap{{"key", a["id"].toString()}, {"title", a["name"].toString()}, {"role", a["role"].toString()},
                                {"level", a["level"].toInt()}, {"busy", working}, {"tags", a["tags"].toArray().toVariantList()},
                                {"proposes", a["proposes"].toBool()},
                                {"doing", now.isEmpty() ? QString() : now[0].toObject()["title"].toString()}};
        }
    m_agentRows.setRows(rows);
    emit agentChanged();
}

// ---- the open party

void Hub::openParty(const QString &id) {
    if (id == m_partyId)
        return;
    m_partyId = id;
    m_detail = {};
    m_thread = {};
    m_threadId = 0;
    m_feed.setRows({});
    m_talk.setRows({});
    emit partyOpened();
    emit partyChanged();
    emit threadOpened();
    readParty();
}

void Hub::readParty() {
    if (m_partyId.isEmpty())
        return;
    read("/parties/" + segment(m_partyId), [this, id = m_partyId](const QJsonDocument &answer) {
        if (id != m_partyId)
            return;
        m_detail = answer.object();
        m_feed.setRows(PartyText::feed(m_detail));
        emit partyChanged();
    });
}

QVariantMap Hub::party() const {
    // Until it is read, what the list knew of it.
    const QJsonObject p = m_detail.isEmpty() ? withId(m_parties, m_partyId) : m_detail["party"].toObject();
    if (p.isEmpty())
        return {};
    const QVariantMap done = PartyText::progress(m_detail);
    return {{"title", p["title"].toString()}, {"goal", p["goal"].toString()}, {"project", p["project_name"].toString()},
            {"projectId", p["project_id"].toString()}, {"status", p["status"].toString()}, {"note", p["note"].toString()},
            {"busy", PartyText::working(p)}, {"crashing", p["crashing"].toBool()}, {"maxAgents", p["max_agents"].toInt()},
            {"done", done["done"]}, {"total", done["total"]}, {"read", !m_detail.isEmpty()}};
}

QVariantList Hub::crew() const {
    QVariantList rows;
    for (const bool working : {true, false})
        for (const auto &value : m_detail["agents"].toArray()) {
            const QJsonObject a = value.toObject();
            const QString status = a["status"].toString();
            if (PartyText::atWork(status) != working)
                continue;
            const QString note = a["failure_reason"].toString(), waits = a["waiting_for"].toString();
            rows << QVariantMap{{"id", a["id"].toString()}, {"name", a["name"].toString()}, {"role", a["role"].toString()},
                                {"status", status}, {"busy", working}, {"own", !a["roster_id"].toString().isEmpty()},
                                {"task", a["title"].toString()}, {"thread", a["thread_id"].toInteger()},
                                {"doing", !note.isEmpty() ? note : status == "waiting" && !waits.isEmpty() ? waits : a["doing"].toString()}};
        }
    return rows;
}

void Hub::openThread(qint64 id) {
    if (id == m_threadId)
        return;
    m_threadId = id;
    m_thread = {};
    m_talk.setRows({});
    emit threadOpened();
    emit threadChanged();
    readThread();
}

void Hub::readThread() {
    if (!m_threadId || m_partyId.isEmpty())
        return;
    read(QString("/parties/%1/threads/%2").arg(segment(m_partyId)).arg(m_threadId), [this, party = m_partyId, id = m_threadId](const QJsonDocument &answer) {
        if (party != m_partyId || id != m_threadId)
            return;
        m_thread = answer.object();
        QVariantList rows;
        const auto add = [&](const QString &key, const QString &kind, const QJsonObject &said) {
            const QString voiced = said["voiced"].toString();
            rows << QVariantMap{{"key", key}, {"kind", kind}, {"who", said["author"].toString()}, {"role", said["role"].toString()},
                                {"text", PartyText::safeMarkdown(voiced.isEmpty() ? said["body"].toString() : voiced)}, {"at", said["created_at"].toDouble()}};
        };
        add("post", "post", m_thread["thread"].toObject());
        for (const auto &c : m_thread["comments"].toArray())
            add(QString("c%1").arg(c.toObject()["id"].toInteger()), c.toObject()["kind"].toString(), c.toObject());
        m_talk.setRows(rows);
        emit threadChanged();
    });
}

void Hub::act(const QByteArray &verb, const QString &rest, const QJsonObject &body, const std::function<void(bool)> &then) {
    if (m_partyId.isEmpty())
        return;
    call(verb, "/parties/" + segment(m_partyId) + rest, body, [this, then](int status, const QJsonDocument &answer) {
        const bool ok = status >= 200 && status < 300;
        if (!ok)
            emit problem(why(status, answer));
        if (then)
            then(ok);
        readParty();
        readThread();
        readParties();
    });
}

void Hub::comment(qint64 thread, const QString &text) {
    const QString words = text.trimmed();
    if (!words.isEmpty())
        act("POST", QString("/threads/%1/comments").arg(thread), {{"body", words}}, [this, party = m_partyId, thread, words](bool ok) {
            if (!ok)
                emit notSent(party, thread, words);
        });
}

void Hub::tellCoordinator(const QString &text) {
    const QString words = text.trimmed(), chat = m_detail["party"].toObject()["coordinator_chat"].toString();
    if (words.isEmpty())
        return;
    if (chat.isEmpty()) {
        emit problem(tr("This party's coordinator can't be reached yet."));
        emit notSent(m_partyId, 0, words);
        return;
    }
    call("POST", "/chats/" + segment(chat) + "/messages", {{"text", words}}, [this, party = m_partyId, words](int status, const QJsonDocument &answer) {
        if (status < 200 || status >= 300) {
            emit problem(why(status, answer));
            emit notSent(party, 0, words);
        }
        readParty();
    });
}

void Hub::stop() { act("POST", "/stop"); }
void Hub::resume() { act("POST", "/resume"); }
void Hub::setMaxAgents(int count) { act("PATCH", "", {{"max_agents", count}}); }
void Hub::stopAgent(const QString &member) { act("POST", "/agents/" + segment(member) + "/stop"); }

void Hub::extend(const QString &text) {
    if (!text.trimmed().isEmpty())
        act("POST", "/extend", {{"text", text.trimmed()}});
}

void Hub::removeParty() {
    const QString id = m_partyId;
    call("DELETE", "/parties/" + segment(id), {}, [this, id](int status, const QJsonDocument &answer) {
        if (status < 200 || status >= 300) {
            emit problem(why(status, answer));
            return;
        }
        if (id == m_partyId)
            openParty({});
        if (const QStringList folders = answer["kept"].toVariant().toStringList(); !folders.isEmpty())
            emit kept(folders);
        readParties();
    });
}

// ---- a new party

void Hub::readDefaults() {
    read("/parties/defaults", [this](const QJsonDocument &answer) {
        m_defaults = answer.object();
        emit defaultsChanged();
    });
}

// Those pinned to the project come along, or else the last party's.
QStringList Hub::crewFor(const QString &project) const {
    QStringList pinned, last;
    for (const auto &value : m_roster) {
        const QJsonObject a = value.toObject();
        const QString id = a["id"].toString();
        if (!project.isEmpty() && a["pins"].toArray().contains(project))
            pinned << id;
        if (m_defaults["crew"].toArray().contains(id))
            last << id;
    }
    return pinned.isEmpty() ? last : pinned;
}

void Hub::throwParty(const QString &goal, const QString &project, const QStringList &crew, int maxAgents) {
    if (m_throwing || goal.trimmed().isEmpty())
        return;
    m_throwing = true;
    emit throwingChanged();
    call("POST", "/parties", {{"goal", goal.trimmed()}, {"project_id", project}, {"crew", QJsonArray::fromStringList(crew)}, {"max_agents", maxAgents}},
         [this](int status, const QJsonDocument &answer) {
             m_throwing = false;
             emit throwingChanged();
             const QString id = answer["id"].toString();
             if (status < 200 || status >= 300 || id.isEmpty()) {
                 emit problem(why(status, answer));
                 readParties(); // it may have begun all the same
                 return;
             }
             readParties();
             emit thrown(id);
         });
}

// ---- a project, an agent

void Hub::openProject(const QString &id) {
    if (id == m_projectId)
        return;
    m_projectId = id;
    m_projectDetail = {};
    emit projectChanged();
    readProject();
}

void Hub::readProject() {
    if (m_projectId.isEmpty())
        return;
    read("/projects/" + segment(m_projectId), [this, id = m_projectId](const QJsonDocument &answer) {
        if (id != m_projectId)
            return;
        m_projectDetail = answer.object();
        emit projectChanged();
    });
}

QVariantMap Hub::project() const {
    const QJsonObject p = m_projectDetail.isEmpty() ? withId(m_projects, m_projectId) : m_projectDetail["project"].toObject();
    if (p.isEmpty())
        return {};
    QJsonArray mine;
    for (const auto &value : m_parties)
        if (value.toObject()["project_id"] == p["id"])
            mine << value;
    QVariantList parties, requests, chats;
    for (const QVariant &row : PartyText::partyRows(mine))
        if (row.toMap()["kind"] == "party")
            parties << row;
    for (const auto &value : m_projectDetail["requests"].toArray())
        if (value.toObject()["status"] == "open")
            requests << value.toObject()["title"].toString();
    for (const auto &value : m_projectDetail["chats"].toArray()) {
        const QJsonObject c = value.toObject();
        if (chats.size() < 8)
            chats << QVariantMap{{"title", c["title"].toString()}, {"busy", c["busy"].toBool()}, {"at", c["updated_at"].toDouble()}};
    }
    const double from = p["xp_level"].toDouble(), to = p["xp_next"].toDouble();
    return {{"id", p["id"].toString()}, {"title", p["name"].toString()}, {"path", p["path"].toString()}, {"machine", p["machine"].toString()},
            {"color", p["color"].toString()}, {"icon", icon(withId(m_projects, p["id"].toString()))}, {"level", p["level"].toInt()}, {"progress", to > from ? (p["xp"].toDouble() - from) / (to - from) : 0},
            {"missing", p["missing"].toBool()}, {"parties", parties}, {"requests", requests}, {"chats", chats}};
}

void Hub::openAgent(const QString &id) {
    if (id == m_agentId)
        return;
    m_agentId = id;
    m_learned = {};
    emit agentChanged();
    readLearned();
}

void Hub::readLearned() {
    if (m_agentId.isEmpty())
        return;
    read("/roster/" + segment(m_agentId) + "/learned", [this, id = m_agentId](const QJsonDocument &answer) {
        if (id != m_agentId)
            return;
        m_learned = answer.object();
        emit agentChanged();
    });
}

QVariantMap Hub::agent() const {
    const QJsonObject a = withId(m_roster, m_agentId);
    if (a.isEmpty())
        return {};
    QVariantList now, skills, notes;
    for (const auto &value : a["now"].toArray())
        now << job(value.toObject());
    for (const auto &value : m_learned["skills"].toArray())
        if (!value.toObject()["dropped"].toBool())
            skills << QVariantMap{{"name", value.toObject()["name"].toString()}, {"text", value.toObject()["description"].toString()}};
    for (const auto &value : m_learned["notes"].toArray())
        notes << value.toObject()["text"].toString();
    const double from = a["xp_level"].toDouble(), to = a["xp_next"].toDouble();
    return {{"id", a["id"].toString()}, {"title", a["name"].toString()}, {"role", a["role"].toString()}, {"prompt", a["prompt"].toString()},
            {"level", a["level"].toInt()}, {"progress", to > from ? (a["xp"].toDouble() - from) / (to - from) : 0},
            {"tags", a["tags"].toArray().toVariantList()}, {"tasks", a["tasks"].toInt()}, {"parties", a["parties"].toInt()},
            {"busy", a["working"].toBool()}, {"now", now}, {"last", a["last"].isObject() ? QVariant(job(a["last"].toObject())) : QVariant()},
            {"skills", skills}, {"notes", notes}, {"proposes", a["proposes"].toBool()}};
}

void Hub::space(QQuickTextDocument *document) const {
    if (document)
        PartyText::space(document->textDocument());
}
