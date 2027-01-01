#include "partytext.h"

#include <QRegularExpression>
#include <QSet>
#include <QTextBlock>
#include <QTextCursor>
#include <QTextDocument>
#include <QTextFrame>
#include <QTextList>
#include <QTextTable>
#include <algorithm>

namespace PartyText {

namespace {

QJsonObject agentWith(const QJsonArray &agents, const QString &field, const QJsonValue &value) {
    for (const auto &a : agents)
        if (!value.isNull() && !value.isUndefined() && a.toObject()[field] == value)
            return a.toObject();
    return {};
}

QVariantMap post(const QString &key, const QString &kind, double at) {
    return {{"key", key}, {"kind", kind}, {"at", at}};
}

QVariantMap update(const QJsonObject &u, bool pinned) {
    QVariantMap row = post(QString("u%1").arg(u["id"].toInteger()), "update", u["created_at"].toDouble());
    const QString headline = u["headline"].toString(), body = u["body"].toString().trimmed();
    row["who"] = "Coordinator";
    row["role"] = "coordinator";
    row["event"] = u["kind"].toString();
    row["title"] = plain(headline);
    row["text"] = plain(body) == plain(headline) ? QString() : safeMarkdown(body);
    row["finished"] = u["finished"].toBool();
    row["pinned"] = pinned;
    return row;
}

} // namespace

QString safeMarkdown(const QString &text) {
    QString out;
    out.reserve(text.size() + 16);
    qsizetype i = 0;
    while (i < text.size()) {
        const QChar c = text[i];
        if (c == '\\' && i + 1 < text.size() && text[i + 1] != '\n') {
            out += text.mid(i, 2);
            i += 2;
        } else if (c == '`') {
            // Code between matching runs of backticks is already literal.
            qsizetype run = i;
            while (run < text.size() && text[run] == '`')
                ++run;
            const QString fence = text.mid(i, run - i);
            qsizetype end = text.indexOf(fence, run);
            while (end >= 0 && end + fence.size() < text.size() && text[end + fence.size()] == '`') {
                while (end < text.size() && text[end] == '`')
                    ++end;
                end = text.indexOf(fence, end);
            }
            const qsizetype stop = end < 0 ? run : end + fence.size();
            out += text.mid(i, stop - i);
            i = stop;
        } else if (c == '<') {
            out += "\\<";
            ++i;
        } else if (c == '!' && i + 1 < text.size() && text[i + 1] == '[') {
            ++i;
        } else {
            out += c;
            ++i;
        }
    }
    return out;
}

void space(QTextDocument *document) {
    if (!document)
        return;
    for (QTextBlock block = document->begin(); block.isValid(); block = block.next()) {
        QTextCursor cursor(block);
        if (cursor.currentTable())
            continue;
        const QTextBlock next = block.next();
        const bool last = !next.isValid();
        const bool inList = block.textList() && next.isValid() && next.textList();
        QTextBlockFormat format;
        format.setTopMargin(0);
        format.setBottomMargin(last ? 0 : inList ? 3 : 9);
        format.setLineHeight(120, QTextBlockFormat::ProportionalHeight);
        cursor.mergeBlockFormat(format);
    }
    for (QTextFrame *frame : document->rootFrame()->childFrames())
        if (auto *table = qobject_cast<QTextTable *>(frame)) {
            QTextTableFormat format = table->format();
            format.setBottomMargin(9);
            format.setTopMargin(6);
            format.setCellPadding(5);
            table->setFormat(format);
        }
}

QString plain(const QString &text) {
    static const QRegularExpression link("\\[([^\\]]*)\\]\\([^)]*\\)"), mark("(^|\\s)(#{1,6}|[-*>])\\s+"), ticks("[*`]+");
    return QString(text).replace(link, "\\1").replace(mark, "\\1").remove(ticks).simplified();
}

QString tweet(const QString &text) {
    constexpr int kTweet = 280;
    const QString s = plain(text);
    if (s.size() <= kTweet && !s.endsWith(u'…'))
        return s;
    qsizetype end = -1;
    for (const char *stop : {". ", "! ", "? "})
        end = qMax(end, s.left(kTweet).lastIndexOf(QLatin1String(stop)));
    if (end > 0)
        return s.left(end + 1);
    return s.size() <= kTweet ? s : s.left(s.lastIndexOf(' ', kTweet - 1)).trimmed() + u'…';
}

bool waitsForYou(const QJsonObject &p) { return p["questions"].toInt() > 0 || p["status"] == "stalled"; }

bool working(const QJsonObject &p) {
    return p["agents_working"].toInt() > 0 || p["coordinator_busy"].toBool() || (p["status"] == "running" && p["crashing"].toBool());
}

bool atWork(const QString &s) { return s == "starting" || s == "working" || s == "checking"; }

QVariantList partyRows(const QJsonArray &parties) {
    QList<QJsonObject> all;
    for (const auto &p : parties)
        all << p.toObject();
    const auto rank = [](const QJsonObject &p) { return waitsForYou(p) ? 0 : p["status"] == "running" ? 1 : 2; };
    std::stable_sort(all.begin(), all.end(), [&](const QJsonObject &a, const QJsonObject &b) {
        return rank(a) != rank(b) ? rank(a) < rank(b) : a["updated_at"].toDouble() > b["updated_at"].toDouble();
    });
    QVariantList rows;
    int last = -1;
    for (const QJsonObject &p : std::as_const(all)) {
        if (rank(p) != last) {
            last = rank(p);
            const char *heading[] = {"waiting", "running", "over"};
            rows << QVariantMap{{"key", QString("h%1").arg(last)}, {"kind", "heading"}, {"heading", heading[last]}};
        }
        const QString status = p["status"].toString();
        const QString state = p["questions"].toInt() > 0 ? "asks" : status != "running" ? status : p["crashing"].toBool() ? "review"
                            : p["agents_working"].toInt() ? "working" : p["coordinator_busy"].toBool() ? "coordinating" : "running";
        rows << QVariantMap{{"key", p["id"].toString()}, {"kind", "party"}, {"title", p["title"].toString()},
                            {"headline", plain(p["headline"].toString())}, {"project", p["project_name"].toString()},
                            {"projectId", p["project_id"].toString()}, {"state", state}, {"busy", working(p)},
                            {"count", state == "asks" ? p["questions"].toInt() : p["agents_working"].toInt()},
                            {"agents", p["agents"].toInt()}, {"at", p["updated_at"].toDouble()}};
    }
    return rows;
}

QString overview(const QJsonObject &th, const QJsonObject &a) {
    if (!th["overview"].toString().isEmpty())
        return th["overview"].toString();
    const QString title = th["title"].toString(), status = a["status"].toString();
    const QJsonObject last = th["last"].toObject();
    const auto about = [&](const QString &text) {
        QString bare = title;
        if (bare.endsWith(u'…'))
            bare.chop(1);
        const QString said = tweet(text);
        if (said.isEmpty() || plain(text).startsWith(plain(bare)))
            return said.isEmpty() ? title : said;
        static const QRegularExpression ended("[.!?…]$");
        return title + (ended.match(title).hasMatch() ? " " : ". ") + said;
    };
    if (th["role"] == "user")
        return about(th["body"].toString());
    if (status == "working" && a["check_state"] == "flag" && !a["check_note"].toString().isEmpty())
        return about(a["check_note"].toString());
    if (status == "working" && !a["doing"].toString().isEmpty())
        return about(a["doing"].toString());
    if (status == "queued")
        return tweet(title);
    // A checker's word is on the post as a tag; the work itself is what to read.
    if (!last.isEmpty() && last["role"] != "checker")
        return about(last["text"].toString());
    return about(th["body"].toString());
}

QVariantMap progress(const QJsonObject &d) {
    const QJsonArray agents = d["agents"].toArray();
    int done = 0, total = 0;
    for (const auto &value : d["threads"].toArray()) {
        const QJsonObject th = value.toObject();
        if (th["kind"] != "task" && th["agent"].toString().isEmpty())
            continue;
        const QString status = agentWith(agents, "thread_id", th["id"])["status"].toString();
        ++total;
        done += !atWork(status) && status != "waiting" && status != "queued";
    }
    return {{"done", done}, {"total", total}};
}

QVariantList feed(const QJsonObject &d) {
    const QJsonObject party = d["party"].toObject();
    const QJsonArray agents = d["agents"].toArray();
    QVariantList rows;
    QSet<qint64> asked;
    for (const auto &value : d["questions"].toArray()) {
        const QJsonObject q = value.toObject();
        asked << q["id"].toInteger();
        QVariantMap row = post(QString("q%1").arg(q["id"].toInteger()), "question", q["created_at"].toDouble());
        row["thread"] = q["id"].toInteger();
        row["who"] = q["author"].toString();
        row["role"] = q["role"].toString();
        row["title"] = q["title"].toString();
        row["text"] = safeMarkdown(q["body"].toString());
        row["options"] = q["options"].toArray().toVariantList();
        row["blocking"] = q["blocking"].toBool(true);
        rows << row;
    }

    // The coordinator's newest word is pinned: the result, once there is one. What happened
    // since (a crash, a new coordinator) goes above it, its earlier words among the posts.
    QList<QJsonObject> updates;
    if (party["status"] == "done" && !party["summary"].toString().isEmpty())
        updates << QJsonObject{{"id", -1}, {"headline", ""}, {"body", party["summary"]}, {"finished", true}, {"kind", ""},
                               {"created_at", party["ended_at"].isDouble() ? party["ended_at"] : party["updated_at"]}};
    for (const auto &u : d["updates"].toArray())
        updates << u.toObject();
    bool pinned = false;
    QVariantList rest;
    for (const QJsonObject &u : std::as_const(updates)) {
        const bool pin = !pinned && u["kind"].toString().isEmpty();
        (pinned ? rest : rows) << update(u, pin);
        pinned |= pin;
    }

    for (const auto &value : d["threads"].toArray()) {
        const QJsonObject th = value.toObject();
        if (asked.contains(th["id"].toInteger()))
            continue;
        const QJsonObject agent = agentWith(agents, "thread_id", th["id"]);
        QVariantMap row = post(QString("t%1").arg(th["id"].toInteger()), "thread", th["updated_at"].toDouble());
        const QString by = th["by"].toString();
        row["thread"] = th["id"].toInteger();
        row["who"] = !by.isEmpty() ? by : !agent.isEmpty() ? agent["name"].toString() : th["author"].toString();
        row["role"] = !by.isEmpty() ? th["by_role"].toString() : !agent.isEmpty() ? agent["role"].toString() : th["role"].toString();
        row["title"] = th["title"].toString();
        row["text"] = safeMarkdown(overview(th, agent));
        row["status"] = agent["status"].toString();
        row["busy"] = atWork(agent["status"].toString());
        row["check"] = !agent.isEmpty() ? agent["check_state"].toString() : th["check_state"].toString();
        row["comments"] = th["comments"].toInt();
        rest << row;
    }
    std::stable_sort(rest.begin(), rest.end(), [](const QVariant &a, const QVariant &b) {
        const QVariantMap x = a.toMap(), y = b.toMap();
        return x["busy"].toBool() != y["busy"].toBool() ? x["busy"].toBool() : x["at"].toDouble() > y["at"].toDouble();
    });
    return rows + rest;
}

} // namespace PartyText
