#pragma once

#include <QAbstractListModel>
#include <QVariantList>

// Rows for a ListView, each a map with its own "key". A new set of rows is
// compared with the old one, so only what changed is redrawn and the view keeps
// its place. Reversed puts the newest first, for a view that grows upwards.
class RowsModel : public QAbstractListModel {
    Q_OBJECT
    Q_PROPERTY(int count READ count NOTIFY countChanged)

public:
    explicit RowsModel(bool reversed = false, QObject *parent = nullptr) : QAbstractListModel(parent), m_reversed(reversed) {}

    int count() const { return m_rows.size(); }
    int rowCount(const QModelIndex &parent = {}) const override { return parent.isValid() ? 0 : m_rows.size(); }
    QVariant data(const QModelIndex &index, int role) const override;
    QHash<int, QByteArray> roleNames() const override { return {{Qt::UserRole, "row"}}; }

    QVariantList rows() const { return m_rows; }
    void setRows(const QVariantList &rows);

signals:
    void countChanged();

private:
    int at(int row) const { return m_reversed ? m_rows.size() - 1 - row : row; }

    bool m_reversed;
    QVariantList m_rows;
};
