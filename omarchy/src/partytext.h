#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QString>
#include <QVariantList>

class QTextDocument;

// Shapes what the Party server sends into rows to draw. The rules are the phone app's
// (app/src/api/parties.ts); keep the two in step.
namespace PartyText {

// Markdown as an agent wrote it, with raw HTML shown as text and pictures left as
// links: a post must not be able to make the app fetch something by itself.
QString safeMarkdown(const QString &text);
// Room between the paragraphs, lists and tables of a drawn post; Qt sets them solid.
void space(QTextDocument *document);

QString plain(const QString &text); // markdown as one line of plain words
QString tweet(const QString &text); // whole sentences, as many as fit a post

bool waitsForYou(const QJsonObject &party);
bool working(const QJsonObject &party);
bool atWork(const QString &agentStatus);

// The parties under headings: those that wait for you, those going on, the rest.
// Each row carries a `state` code; the words for it are the window's.
QVariantList partyRows(const QJsonArray &parties);

// A party's page: its questions, what happened to it, the coordinator's last word, then
// what is being worked on and the rest by time.
QVariantList feed(const QJsonObject &detail);

// How a thread goes, in words that stand without its title.
QString overview(const QJsonObject &thread, const QJsonObject &agent);

// Tasks handed out in a party, and how many are done: {done, total}.
QVariantMap progress(const QJsonObject &detail);

} // namespace PartyText
