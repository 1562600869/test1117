import json
import os
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from datetime import datetime

from db import (
    init_db,
    get_homestays, add_homestay, update_homestay, delete_homestay,
    get_room_types, add_room_type, update_room_type, delete_room_type,
    get_bookings, add_booking, update_booking_status,
    check_availability, get_monthly_stats, can_transition_status,
    STATUS_FLOW, validate_status
)

STATIC_DIR = os.path.dirname(os.path.abspath(__file__))
MIME_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
}


class RequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, message, status=400):
        self._send_json({'success': False, 'error': message}, status)

    def _send_success(self, data=None):
        resp = {'success': True}
        if data is not None:
            resp.update(data)
        self._send_json(resp)

    def _parse_body(self):
        length = int(self.headers.get('Content-Length', 0))
        if length == 0:
            return {}
        body = self.rfile.read(length)
        try:
            return json.loads(body.decode('utf-8'))
        except json.JSONDecodeError:
            return None

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == '/' or path == '/index.html':
            return self._serve_static('/index.html')

        if path.startswith('/api/'):
            return self._handle_api_get(path, parsed)

        return self._serve_static(path)

    def _serve_static(self, path):
        if path.startswith('/'):
            path = path[1:]
        file_path = os.path.join(STATIC_DIR, path)
        if not os.path.isfile(file_path):
            return self._send_error('File not found', 404)

        ext = os.path.splitext(file_path)[1].lower()
        mime = MIME_TYPES.get(ext, 'application/octet-stream')

        with open(file_path, 'rb') as f:
            content = f.read()

        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _handle_api_get(self, path, parsed):
        query = parse_qs(parsed.query)

        if path == '/api/homestays':
            return self._send_success({'data': get_homestays()})

        if path == '/api/room-types':
            return self._send_success({'data': get_room_types()})

        if path == '/api/bookings':
            return self._send_success({'data': get_bookings()})

        if path == '/api/availability':
            try:
                room_type_id = int(query['room_type_id'][0])
                checkin = query['checkin'][0]
                checkout = query['checkout'][0]
                exclude_id = query.get('exclude_id', [None])[0]
                if exclude_id:
                    exclude_id = int(exclude_id)
            except (KeyError, ValueError):
                return self._send_error('参数错误：需要 room_type_id, checkin, checkout')

            try:
                datetime.strptime(checkin, '%Y-%m-%d')
                datetime.strptime(checkout, '%Y-%m-%d')
            except ValueError:
                return self._send_error('日期格式错误，应为 YYYY-MM-DD')

            available = check_availability(room_type_id, checkin, checkout, exclude_id)
            return self._send_success({'available': available})

        if path == '/api/monthly-stats':
            now = datetime.now()
            year = int(query.get('year', [now.year])[0])
            month = int(query.get('month', [now.month])[0])
            stats = get_monthly_stats(year, month)
            return self._send_success({'data': stats, 'year': year, 'month': month})

        if path == '/api/status-flow':
            return self._send_success({'data': STATUS_FLOW})

        return self._send_error('Unknown endpoint', 404)

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._parse_body()
        if body is None:
            return self._send_error('Invalid JSON body')

        if path == '/api/homestays':
            name = body.get('name', '').strip()
            address = body.get('address', '').strip()
            if not name or not address:
                return self._send_error('民宿名和地址不能为空')
            new_id = add_homestay(name, address)
            return self._send_success({'id': new_id})

        if path == '/api/room-types':
            name = body.get('name', '').strip()
            try:
                homestay_id = int(body.get('homestay_id'))
                max_guests = int(body.get('max_guests'))
                price_per_night = int(body.get('price_per_night'))
            except (ValueError, TypeError):
                return self._send_error('参数类型错误')
            if not name:
                return self._send_error('房型名不能为空')
            if max_guests <= 0 or price_per_night <= 0:
                return self._send_error('入住人数和价格必须大于0')
            new_id = add_room_type(name, homestay_id, max_guests, price_per_night)
            return self._send_success({'id': new_id})

        if path == '/api/bookings':
            guest_name = body.get('guest_name', '').strip()
            guest_phone = body.get('guest_phone', '').strip()
            try:
                room_type_id = int(body.get('room_type_id'))
            except (ValueError, TypeError):
                return self._send_error('参数类型错误')
            checkin = body.get('checkin_date', '').strip()
            checkout = body.get('checkout_date', '').strip()

            if not guest_name or not guest_phone or not checkin or not checkout:
                return self._send_error('请填写完整信息')

            try:
                checkin_dt = datetime.strptime(checkin, '%Y-%m-%d')
                checkout_dt = datetime.strptime(checkout, '%Y-%m-%d')
            except ValueError:
                return self._send_error('日期格式错误，应为 YYYY-MM-DD')

            if checkout_dt <= checkin_dt:
                return self._send_error('离店日期必须晚于入住日期')

            if not check_availability(room_type_id, checkin, checkout):
                return self._send_error('该房型在此时间段已被预订')

            new_id = add_booking(guest_name, guest_phone, room_type_id, checkin, checkout)
            return self._send_success({'id': new_id})

        return self._send_error('Unknown endpoint', 404)

    def do_PUT(self):
        path = urlparse(self.path).path
        body = self._parse_body()
        if body is None:
            return self._send_error('Invalid JSON body')

        parts = path.strip('/').split('/')

        if len(parts) == 3 and parts[0] == 'api' and parts[1] == 'homestays':
            try:
                homestay_id = int(parts[2])
            except ValueError:
                return self._send_error('ID错误')
            name = body.get('name', '').strip()
            address = body.get('address', '').strip()
            if not name or not address:
                return self._send_error('民宿名和地址不能为空')
            if update_homestay(homestay_id, name, address):
                return self._send_success()
            return self._send_error('更新失败', 404)

        if len(parts) == 3 and parts[0] == 'api' and parts[1] == 'room-types':
            try:
                room_type_id = int(parts[2])
            except ValueError:
                return self._send_error('ID错误')
            name = body.get('name', '').strip()
            try:
                homestay_id = int(body.get('homestay_id'))
                max_guests = int(body.get('max_guests'))
                price_per_night = int(body.get('price_per_night'))
            except (ValueError, TypeError):
                return self._send_error('参数类型错误')
            if not name:
                return self._send_error('房型名不能为空')
            if max_guests <= 0 or price_per_night <= 0:
                return self._send_error('入住人数和价格必须大于0')
            if update_room_type(room_type_id, name, homestay_id, max_guests, price_per_night):
                return self._send_success()
            return self._send_error('更新失败', 404)

        if len(parts) == 4 and parts[0] == 'api' and parts[1] == 'bookings' and parts[3] == 'status':
            try:
                booking_id = int(parts[2])
            except ValueError:
                return self._send_error('ID错误')
            new_status = body.get('status', '').strip()
            if not validate_status(new_status):
                return self._send_error(f'状态错误，必须是：{", ".join(STATUS_FLOW)}')
            try:
                if update_booking_status(booking_id, new_status):
                    return self._send_success()
                return self._send_error('状态更新失败，可能是状态流转不合法或预订不存在')
            except ValueError as e:
                return self._send_error(str(e))

        return self._send_error('Unknown endpoint', 404)

    def do_DELETE(self):
        path = urlparse(self.path).path
        parts = path.strip('/').split('/')

        if len(parts) == 3 and parts[0] == 'api' and parts[1] == 'homestays':
            try:
                homestay_id = int(parts[2])
            except ValueError:
                return self._send_error('ID错误')
            if delete_homestay(homestay_id):
                return self._send_success()
            return self._send_error('删除失败', 404)

        if len(parts) == 3 and parts[0] == 'api' and parts[1] == 'room-types':
            try:
                room_type_id = int(parts[2])
            except ValueError:
                return self._send_error('ID错误')
            if delete_room_type(room_type_id):
                return self._send_success()
            return self._send_error('删除失败', 404)

        return self._send_error('Unknown endpoint', 404)


def main():
    init_db()
    server = HTTPServer(('localhost', 9173), RequestHandler)
    print('民宿预订管理系统已启动：http://localhost:9173')
    print('按 Ctrl+C 停止服务')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n服务已停止')
        server.server_close()


if __name__ == '__main__':
    main()
