#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QNetworkAccessManager>
#include <QObject>
#include <QQuickTextDocument>
#include <QSet>
#include <QTimer>
#include <QUrl>
#include <functional>

#include "rowsmodel.h"

// The Party server: its projects, Joe's agents, the parties and the one that is open.
// Everything is asked for again every few seconds while the window is in front, and
// slowly behind it. What the server said last stays on screen while it doesn't answer.
class Hub : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool connected READ connected NOTIFY connectionChanged) // it has an address and a token
    Q_PROPERTY(QString server READ server NOTIFY connectionChanged)
    Q_PROPERTY(bool refused READ refused NOTIFY connectionChanged) // the server didn't take the token
    Q_PROPERTY(bool connecting READ connecting NOTIFY connectionChanged)
    Q_PROPERTY(bool offline READ offline NOTIFY offlineChanged)
    Q_PROPERTY(bool shown READ shown WRITE setShown NOTIFY shownChanged)

    Q_PROPERTY(RowsModel *parties READ parties CONSTANT)
    Q_PROPERTY(RowsModel *projects READ projects CONSTANT)
    Q_PROPERTY(RowsModel *agents READ agents CONSTANT)
    Q_PROPERTY(bool loaded READ loaded NOTIFY loadedChanged)
    Q_PROPERTY(int waiting READ waiting NOTIFY loadedChanged) // parties that wait for him

    Q_PROPERTY(QString partyId READ partyId NOTIFY partyOpened)
    Q_PROPERTY(QVariantMap party READ party NOTIFY partyChanged)
    Q_PROPERTY(QVariantList crew READ crew NOTIFY partyChanged)
    Q_PROPERTY(RowsModel *feed READ feed CONSTANT)
    Q_PROPERTY(qint64 threadId READ threadId NOTIFY threadOpened)
    Q_PROPERTY(QString threadTitle READ threadTitle NOTIFY threadChanged)
    Q_PROPERTY(RowsModel *talk READ talk CONSTANT)

    Q_PROPERTY(QString projectId READ projectId NOTIFY projectChanged)
    Q_PROPERTY(QVariantMap project READ project NOTIFY projectChanged)
    Q_PROPERTY(QString agentId READ agentId NOTIFY agentChanged)
    Q_PROPERTY(QVariantMap agent READ agent NOTIFY agentChanged)
    Q_PROPERTY(bool throwing READ throwing NOTIFY throwingChanged)

public:
    // `config` is Party's own client.toml, which its command line tools read too.
    // Projects' icons are kept in the folder `icons`, and there are none without one.
    explicit Hub(const QString &config, const QString &icons = {}, QObject *parent = nullptr);
    static QString defaultConfig();
    static QString defaultIcons();

    bool connected() const { return !m_connecting && m_url.isValid() && !m_token.isEmpty(); }
    QString server() const { return m_url.toString(); }
    bool refused() const { return m_refused; }
    bool connecting() const { return m_connecting; }
    bool offline() const { return m_offline; }
    bool shown() const { return m_shown; }
    void setShown(bool shown);
    RowsModel *parties() { return &m_partyRows; }
    RowsModel *projects() { return &m_projectRows; }
    RowsModel *agents() { return &m_agentRows; }
    bool loaded() const { return m_loaded; }
    int waiting() const;
    QString partyId() const { return m_partyId; }
    QVariantMap party() const;
    QVariantList crew() const;
    RowsModel *feed() { return &m_feed; }
    qint64 threadId() const { return m_threadId; }
    QString threadTitle() const { return m_thread["thread"].toObject()["title"].toString(); }
    RowsModel *talk() { return &m_talk; }
    QString projectId() const { return m_projectId; }
    QVariantMap project() const;
    QString agentId() const { return m_agentId; }
    QVariantMap agent() const;
    bool throwing() const { return m_throwing; }

    // Tries the address and token, and keeps them once the server has taken them.
    Q_INVOKABLE void connectTo(const QString &server, const QString &token);
    Q_INVOKABLE void refresh();

    Q_INVOKABLE void openParty(const QString &id);
    Q_INVOKABLE void openThread(qint64 id); // 0 goes back to the feed
    Q_INVOKABLE void comment(qint64 thread, const QString &text);
    Q_INVOKABLE void tellCoordinator(const QString &text);
    Q_INVOKABLE void stop();
    Q_INVOKABLE void resume();
    Q_INVOKABLE void extend(const QString &text);
    Q_INVOKABLE void setMaxAgents(int count);
    Q_INVOKABLE void stopAgent(const QString &member);
    Q_INVOKABLE void removeParty();

    // What a new party starts with: {crew, maxAgents}, for `project` ("" is a new one).
    Q_INVOKABLE void readDefaults();
    Q_INVOKABLE QStringList crewFor(const QString &project) const;
    Q_INVOKABLE int usualAgents() const { return m_defaults["max_agents"].toInt(4); }
    Q_INVOKABLE void throwParty(const QString &goal, const QString &project, const QStringList &crew, int maxAgents);

    Q_INVOKABLE void openProject(const QString &id);
    Q_INVOKABLE void openAgent(const QString &id);
    Q_INVOKABLE void space(QQuickTextDocument *document) const;

signals:
    void connectionChanged();
    void offlineChanged();
    void shownChanged();
    void loadedChanged();
    void partyOpened();
    void partyChanged();
    void threadOpened();
    void threadChanged();
    void projectChanged();
    void agentChanged();
    void throwingChanged();
    void defaultsChanged();
    void thrown(const QString &id);
    void problem(const QString &why);
    void kept(const QStringList &folders); // a deleted party's work that wasn't merged
    // Words that didn't go, to put back in the box they came from.
    void notSent(const QString &party, qint64 thread, const QString &text);

private:
    using Done = std::function<void(int status, const QJsonDocument &answer)>;
    void call(const QByteArray &verb, const QString &path, const QJsonObject &body, const Done &done);
    void read(const QString &path, const std::function<void(const QJsonDocument &)> &done);
    // Something done to the open party: what went wrong is said, and the party read again.
    void act(const QByteArray &verb, const QString &rest, const QJsonObject &body = {}, const std::function<void(bool)> &then = {});
    QString why(int status, const QJsonDocument &answer) const;
    void setOffline(bool offline);
    void readParties();
    void readParty();
    void readThread();
    void readProject();
    void readLearned();
    void drawProjects();
    void drawParties();
    void readIcons();
    QString iconFile(const QJsonObject &project) const; // "" for a project without one
    QString icon(const QJsonObject &project) const;     // its address, once it is here
    void drawAgents();
    void schedule();
    bool keep() const;

    QString m_config;
    QString m_icons;
    QSet<QString> m_iconsAsked; // on their way, or not to be had
    QUrl m_url;
    QString m_token;
    bool m_refused = false;
    bool m_connecting = false;
    bool m_offline = false;
    bool m_shown = false;
    bool m_loaded = false;
    bool m_throwing = false;
    QNetworkAccessManager m_network;
    QTimer m_timer;
    int m_tick = 0;
    QSet<QString> m_reading;

    QJsonArray m_parties, m_projects, m_roster;
    RowsModel m_partyRows, m_projectRows, m_agentRows, m_feed, m_talk;
    QString m_partyId, m_projectId, m_agentId;
    QJsonObject m_detail, m_thread, m_projectDetail, m_learned, m_defaults;
    qint64 m_threadId = 0;
};
