import sqlite3
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bookings.db')

STATUS_FLOW = ['待确认', '已确认', '已入住', '已退房', '已取消']
VALID_STATUSES = set(STATUS_FLOW)


def validate_status(status):
    return status in VALID_STATUSES


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def init_db():
    conn = get_conn()
    c = conn.cursor()

    c.execute('''
        CREATE TABLE IF NOT EXISTS homestays (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            address TEXT NOT NULL
        )
    ''')

    c.execute('''
        CREATE TABLE IF NOT EXISTS room_types (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            homestay_id INTEGER NOT NULL,
            max_guests INTEGER NOT NULL,
            price_per_night INTEGER NOT NULL,
            FOREIGN KEY (homestay_id) REFERENCES homestays(id) ON DELETE CASCADE
        )
    ''')

    c.execute('''
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guest_name TEXT NOT NULL,
            guest_phone TEXT NOT NULL,
            room_type_id INTEGER NOT NULL,
            checkin_date TEXT NOT NULL,
            checkout_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT '待确认',
            FOREIGN KEY (room_type_id) REFERENCES room_types(id) ON DELETE CASCADE,
            CHECK (status IN ('待确认', '已确认', '已入住', '已退房', '已取消'))
        )
    ''')

    _ensure_booking_constraints(conn)

    conn.commit()
    conn.close()


def _ensure_booking_constraints(conn):
    c = conn.cursor()

    try:
        c.execute('SELECT sql FROM sqlite_master WHERE type="table" AND name="bookings"')
        sql = c.fetchone()[0]
        if 'CHECK' not in sql:
            c.execute('PRAGMA foreign_keys = OFF')
            c.execute('''
                CREATE TABLE bookings_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guest_name TEXT NOT NULL,
                    guest_phone TEXT NOT NULL,
                    room_type_id INTEGER NOT NULL,
                    checkin_date TEXT NOT NULL,
                    checkout_date TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT '待确认',
                    FOREIGN KEY (room_type_id) REFERENCES room_types(id) ON DELETE CASCADE,
                    CHECK (status IN ('待确认', '已确认', '已入住', '已退房', '已取消'))
                )
            ''')
            c.execute('''
                INSERT INTO bookings_new (id, guest_name, guest_phone, room_type_id, checkin_date, checkout_date, status)
                SELECT id, guest_name, guest_phone, room_type_id, checkin_date, checkout_date, status FROM bookings
            ''')
            c.execute('DROP TABLE bookings')
            c.execute('ALTER TABLE bookings_new RENAME TO bookings')
            c.execute('PRAGMA foreign_keys = ON')
    except Exception:
        pass

    c.execute('DROP TRIGGER IF EXISTS validate_booking_status_insert')
    c.execute('DROP TRIGGER IF EXISTS validate_booking_status_update')

    c.execute('''
        CREATE TRIGGER validate_booking_status_insert
        BEFORE INSERT ON bookings
        FOR EACH ROW
        WHEN NEW.status NOT IN ('待确认', '已确认', '已入住', '已退房', '已取消')
        BEGIN
            SELECT RAISE(ABORT, '无效的预订状态');
        END
    ''')

    c.execute('''
        CREATE TRIGGER validate_booking_status_update
        BEFORE UPDATE ON bookings
        FOR EACH ROW
        WHEN NEW.status NOT IN ('待确认', '已确认', '已入住', '已退房', '已取消')
           OR OLD.status = '已取消'
           OR (NEW.status = '已确认' AND OLD.status != '待确认')
           OR (NEW.status = '已入住' AND OLD.status != '已确认')
           OR (NEW.status = '已退房' AND OLD.status != '已入住')
           OR (NEW.status = '已取消' AND OLD.status = '已退房')
        BEGIN
            SELECT RAISE(ABORT, '状态流转不合法：' || OLD.status || ' -> ' || NEW.status);
        END
    ''')


def check_availability(room_type_id, checkin_date, checkout_date, exclude_booking_id=None):
    conn = get_conn()
    c = conn.cursor()
    query = '''
        SELECT COUNT(*) FROM bookings
        WHERE room_type_id = ?
          AND status != '已取消'
          AND checkin_date < ?
          AND checkout_date > ?
    '''
    params = [room_type_id, checkout_date, checkin_date]
    if exclude_booking_id:
        query += ' AND id != ?'
        params.append(exclude_booking_id)
    c.execute(query, params)
    count = c.fetchone()[0]
    conn.close()
    return count == 0


def can_transition_status(current_status, new_status):
    if current_status == '已取消':
        return False
    if new_status == '已取消':
        return current_status != '已退房'
    try:
        current_idx = STATUS_FLOW.index(current_status)
        new_idx = STATUS_FLOW.index(new_status)
        return new_idx == current_idx + 1 and new_status != '已取消'
    except ValueError:
        return False


def get_homestays():
    conn = get_conn()
    c = conn.cursor()
    c.execute('SELECT * FROM homestays ORDER BY id')
    rows = c.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def add_homestay(name, address):
    conn = get_conn()
    c = conn.cursor()
    c.execute('INSERT INTO homestays (name, address) VALUES (?, ?)', (name, address))
    conn.commit()
    new_id = c.lastrowid
    conn.close()
    return new_id


def update_homestay(homestay_id, name, address):
    conn = get_conn()
    c = conn.cursor()
    c.execute('UPDATE homestays SET name=?, address=? WHERE id=?', (name, address, homestay_id))
    conn.commit()
    changed = c.rowcount > 0
    conn.close()
    return changed


def delete_homestay(homestay_id):
    conn = get_conn()
    c = conn.cursor()
    c.execute('DELETE FROM homestays WHERE id=?', (homestay_id,))
    conn.commit()
    changed = c.rowcount > 0
    conn.close()
    return changed


def get_room_types():
    conn = get_conn()
    c = conn.cursor()
    c.execute('''
        SELECT rt.*, h.name as homestay_name
        FROM room_types rt
        JOIN homestays h ON rt.homestay_id = h.id
        ORDER BY rt.id
    ''')
    rows = c.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def add_room_type(name, homestay_id, max_guests, price_per_night):
    conn = get_conn()
    c = conn.cursor()
    c.execute('''
        INSERT INTO room_types (name, homestay_id, max_guests, price_per_night)
        VALUES (?, ?, ?, ?)
    ''', (name, homestay_id, max_guests, price_per_night))
    conn.commit()
    new_id = c.lastrowid
    conn.close()
    return new_id


def update_room_type(room_type_id, name, homestay_id, max_guests, price_per_night):
    conn = get_conn()
    c = conn.cursor()
    c.execute('''
        UPDATE room_types
        SET name=?, homestay_id=?, max_guests=?, price_per_night=?
        WHERE id=?
    ''', (name, homestay_id, max_guests, price_per_night, room_type_id))
    conn.commit()
    changed = c.rowcount > 0
    conn.close()
    return changed


def delete_room_type(room_type_id):
    conn = get_conn()
    c = conn.cursor()
    c.execute('DELETE FROM room_types WHERE id=?', (room_type_id,))
    conn.commit()
    changed = c.rowcount > 0
    conn.close()
    return changed


def get_bookings():
    conn = get_conn()
    c = conn.cursor()
    c.execute('''
        SELECT b.*, rt.name as room_type_name, rt.price_per_night,
               h.name as homestay_name, h.id as homestay_id
        FROM bookings b
        JOIN room_types rt ON b.room_type_id = rt.id
        JOIN homestays h ON rt.homestay_id = h.id
        ORDER BY b.checkin_date DESC
    ''')
    rows = c.fetchall()
    conn.close()
    result = []
    for row in rows:
        d = dict(row)
        checkin = datetime.strptime(d['checkin_date'], '%Y-%m-%d')
        checkout = datetime.strptime(d['checkout_date'], '%Y-%m-%d')
        nights = (checkout - checkin).days
        d['nights'] = nights
        d['total_price'] = d['price_per_night'] * nights
        result.append(d)
    return result


def add_booking(guest_name, guest_phone, room_type_id, checkin_date, checkout_date):
    conn = get_conn()
    c = conn.cursor()
    status = '待确认'
    if not validate_status(status):
        conn.close()
        raise ValueError(f'无效的状态值: {status}')
    c.execute('''
        INSERT INTO bookings (guest_name, guest_phone, room_type_id, checkin_date, checkout_date, status)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (guest_name, guest_phone, room_type_id, checkin_date, checkout_date, status))
    conn.commit()
    new_id = c.lastrowid
    conn.close()
    return new_id


def update_booking_status(booking_id, new_status):
    if not validate_status(new_status):
        raise ValueError(f'无效的状态值: {new_status}')

    conn = get_conn()
    c = conn.cursor()
    c.execute('SELECT status FROM bookings WHERE id=?', (booking_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return False
    current_status = row['status']
    if not can_transition_status(current_status, new_status):
        conn.close()
        return False
    try:
        c.execute('UPDATE bookings SET status=? WHERE id=?', (new_status, booking_id))
        conn.commit()
        changed = c.rowcount > 0
        conn.close()
        return changed
    except sqlite3.Error as e:
        conn.close()
        return False


def get_monthly_stats(year, month):
    conn = get_conn()
    c = conn.cursor()
    month_str = f'{year:04d}-{month:02d}'
    c.execute('''
        SELECT h.id as homestay_id, h.name as homestay_name,
               COUNT(b.id) as booking_count,
               SUM(rt.price_per_night * (julianday(b.checkout_date) - julianday(b.checkin_date))) as total_revenue
        FROM homestays h
        JOIN room_types rt ON h.id = rt.homestay_id
        LEFT JOIN bookings b ON rt.id = b.room_type_id
            AND b.status != '已取消'
            AND strftime('%Y-%m', b.checkin_date) = ?
        GROUP BY h.id, h.name
        ORDER BY h.id
    ''', (month_str,))
    rows = c.fetchall()
    conn.close()
    result = []
    for row in rows:
        d = dict(row)
        d['total_revenue'] = int(d['total_revenue'] or 0)
        result.append(d)
    return result
