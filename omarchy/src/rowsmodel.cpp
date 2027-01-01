#include "rowsmodel.h"

QVariant RowsModel::data(const QModelIndex &index, int role) const {
    return role == Qt::UserRole && checkIndex(index, CheckIndexOption::IndexIsValid) ? m_rows[at(index.row())] : QVariant();
}

void RowsModel::setRows(const QVariantList &rows) {
    const auto key = [](const QVariant &row) { return row.toMap().value("key"); };
    const int before = m_rows.size();

    // What the two share at the start and at the end stays; the middle is replaced.
    int head = 0;
    while (head < m_rows.size() && head < rows.size() && key(m_rows[head]) == key(rows[head]))
        ++head;
    int tail = 0;
    while (tail < m_rows.size() - head && tail < rows.size() - head
           && key(m_rows[m_rows.size() - 1 - tail]) == key(rows[rows.size() - 1 - tail]))
        ++tail;

    if (const int gone = m_rows.size() - head - tail; gone > 0) {
        const int first = m_reversed ? tail : head;
        beginRemoveRows({}, first, first + gone - 1);
        m_rows.remove(head, gone);
        endRemoveRows();
    }
    if (const int fresh = rows.size() - head - tail; fresh > 0) {
        const int first = m_reversed ? tail : head;
        beginInsertRows({}, first, first + fresh - 1);
        for (int i = 0; i < fresh; ++i)
            m_rows.insert(head + i, rows[head + i]);
        endInsertRows();
    }
    for (int i = 0; i < rows.size(); ++i) {
        if (m_rows[i] == rows[i])
            continue;
        m_rows[i] = rows[i];
        const QModelIndex changed = index(at(i));
        emit dataChanged(changed, changed);
    }
    if (m_rows.size() != before)
        emit countChanged();
}
