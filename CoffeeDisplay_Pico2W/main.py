import bluetooth
import network
import epd_v2
import struct
import time
import machine
import framebuf
import sprites
import gc
from hzdr_logo import logo_data, logo_width, logo_height

from writer import Writer
import font_clock
import font_text

rtc = machine.RTC()

def timestamp():
    try:
        t = time.localtime()
        return "%02d:%02d:%02d" % (t[3], t[4], t[5])
    except Exception:
        return "--:--:--"

def log(msg):
    print("[%s] %s" % (timestamp(), msg))

# Kurze Pause zum Einschwingen der Spannung bei Netzteilen
time.sleep(2.0)

log("=== Coffee Monitor: Modern Tile Dashboard ===")

# --- BLE SCANNER SETUP ---
ble = bluetooth.BLE()
log("> wake up radio chip via WLAN")
wlan = network.WLAN(network.STA_IF)
wlan.active(True)
time.sleep(0.5)
log("> activate BLE")
ble.active(True)

epd = epd_v2.EPD_7in5()

is_sleeping = False

# --- BLUETOOTH IRQ ---
new_ble_data = None
ble_update_flag = False
rejected_raw = None
rejected_flag = False
rejected_addr = None
rx_addr = None

def bt_irq(event, data):
    global new_ble_data, ble_update_flag, rejected_raw, rejected_flag, rejected_addr, rx_addr
    if event == 5: # _IRQ_SCAN_RESULT
        _, addr, _, _, adv_data = data

        i = 0
        found_data = None
        adv_len = len(adv_data)
        while i + 1 < adv_len:
            length = adv_data[i]
            if length == 0 or (i + 1 + length) > adv_len:
                break
            type = adv_data[i+1]
            if type == 0xFF: # Manufacturer Specific Data
                found_data = adv_data[i+2 : i+1+length]
                break
            i += 1 + length

        if found_data and len(found_data) >= 20 and found_data[0:2] == b'\xfe\xca':
            # Fuehrende Nullbytes tolerieren, sofern dahinter noch ein
            # vollstaendiges 18-Byte-Paket (15 Kannen + 3 Vorräte) steht.
            raw_payload = found_data[2:]
            off = 0
            max_off = len(raw_payload) - 18
            while off < max_off and raw_payload[off] == 0:
                off += 1
            candidate = raw_payload[off:off + 18]

            # Auf plausiblen Zeitstempel und Kannen-Inhalte pruefen.
            # Kaputte/verschobene Pakete werden verworfen; gueltige Pakete
            # werden unabhaengig von einer evtl. wechselnden BLE-Adresse
            # akzeptiert.
            hour = candidate[0]
            minute = candidate[1]
            day = candidate[2]
            month = candidate[3]
            year = candidate[4] | (candidate[5] << 8)
            n_pots = candidate[6]
            fills_ok = n_pots <= 4
            if fills_ok:
                for i in range(4):
                    if (candidate[7 + i * 2] & 0x07) > 6:
                        fills_ok = False
                        break
            if (fills_ok and hour <= 23 and minute <= 59 and
                    1 <= day <= 31 and 1 <= month <= 12 and
                    2024 <= year <= 2100):
                new_ble_data = bytes(candidate)
                rx_addr = bytes(addr)
                ble_update_flag = True
            else:
                rejected_raw = bytes(raw_payload[:18])
                rejected_addr = bytes(addr)
                rejected_flag = True

ble.irq(bt_irq)
log("> activate gap_scan")
ble.gap_scan(0, 30000, 30000)

# --- ZEICHEN-FUNKTIONEN ---
class DisplayProxy(framebuf.FrameBuffer):
    def __init__(self, fb_data, w, h, fmt):
        super().__init__(fb_data, w, h, fmt)
        self.width = w
        self.height = h
    
display_proxy = DisplayProxy(epd.imageblack, 800, 480, framebuf.MONO_HLSB)
clock_writer = Writer(display_proxy, font_clock)
text_writer = Writer(display_proxy, font_text)

logo_fb = framebuf.FrameBuffer(
    logo_data, 
    logo_width, 
    logo_height, 
    framebuf.MONO_HLSB
)

# Layout passend zum 3D-Overlay:
# 3 Kannenfenster (Mitte ca. 100 / 300 / 500 px) + rechte Spalte für Vorräte.
POT_X0 = 13
POT_PITCH = 200
POT_Y = 135
POT_W = 175
POT_H = 288

SUPPLY_X = 605
SUPPLY_Y = 136
SUPPLY_W = 185
SUPPLY_H = 292
SUPPLY_LINES = ("Kaffee", "Milch", "Filter")
# Ab diesem Wert ist der Balken voll; alles darueber bleibt ebenfalls voll.
# Bei Bedarf je Vorrat anpassen, z.B. (10, 10, 20).
SUPPLY_MAX = (10, 10, 3)

# 32x32 Symbole (MONO_HLSB, 0 = schwarz, 1 = weiss)
_ICON_BEANS = b'\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xfe\x1f\xff\xff\xfc\x0f\xff\xff\xf8\x07\xff\xff\xf0\x03\xf8\x7f\xe1\xa1\xf0?\xe3\x91\xe0\x1f\xe3\xd1\xc0\x0f\xc7\xc8\x86\x87\xc7\xd8\x8eG\xc7\x98\x8fG\xc7\xb8\x1f#\xc78\x1fc\xc78\x1ec\xc7\xb8\x1e\xe3\xc7\x98\x1c\xe3\xe3\x91\x1c\xe3\xe3\x91\x1e\xe3\xe1\xa1\x1ec\xf0\x03\x8eG\xf8\x07\x8eG\xfc\x0f\x86\x87\xfe\x1f\xc0\x0f\xff\xff\xe0\x1f\xff\xff\xf0?\xff\xff\xf8\x7f\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff'
_ICON_MILK = b'\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xe0\x03\xff\xff\xc0\x01\xff\xff\x80\x00\xff\xff\x8f8\xff\xff\x1f<\x7f\xff\x1f<\x7f\xfe?>?\xfe?>?\xfc\x00\x00\x1f\xfe\xff\xff\xbf\xfe\xff\xff\xbf\xfe\xff\xff\xbf\xfe\xff\xff\xbf\xfe\xff\xff\xbf\xfe\xc0\x01\xbf\xfe\xc0\x01\xbf\xfe\xc0\x01\xbf\xfe\xff\xff\xbf\xfe\xff\xff\xbf\xfe\xc0\x0f\xbf\xfe\xc0\x0f\xbf\xfe\xc0\x0f\xbf\xfe\xff\xff\xbf\xfe\xff\xff\xbf\xfe\xff\xff\xbf\xfe\xff\xff\xbf\xfe\x00\x00?\xff\xff\xff\xff\xff\xff\xff\xff'
_ICON_FILTER = b'\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\xf0\x00\x00\x07\xe0\x00\x00\x03\xe0\x00\x00\x03\xf1\xff\xff\xc7\xf1\xff\xff\xc7\xf8\xff\xff\x8f\xf8\xff\xff\x8f\xfc\x00\x00\x1f\xfc\x00\x00\x1f\xfe?\xfe?\xfe?\xfe?\xff\x1f\xfc\x7f\xff\x00\x00\x7f\xff\x80\x00\xff\xff\x8f\xf8\xff\xff\xc7\xf1\xff\xff\xc7\xf1\xff\xff\xe0\x03\xff\xff\xe0\x03\xff\xff\xf0\x07\xff\xff\xf0\x07\xff\xff\xf8\x0f\xff\xff\x80\x00\xff\xff\x80\x00\xff\xff\x80\x00\xff\xff\xff\xff\xff\xff\xff\xff\xff'
supply_icons = (
    framebuf.FrameBuffer(bytearray(_ICON_BEANS), 32, 32, framebuf.MONO_HLSB),
    framebuf.FrameBuffer(bytearray(_ICON_MILK), 32, 32, framebuf.MONO_HLSB),
    framebuf.FrameBuffer(bytearray(_ICON_FILTER), 32, 32, framebuf.MONO_HLSB),
)

def dither_rect(x, y, w, h):
    for py in range(y, y + h):
        start_x = x if py % 2 == 0 else x + 1
        for px in range(start_x, x + w, 2):
            display_proxy.pixel(px, py, 0x00)

def dither_erase_rect(x, y, w, h):
    for py in range(y, y + h):
        start_x = x if py % 2 == 0 else x + 1
        for px in range(start_x, x + w, 2):
            display_proxy.pixel(px, py, 0xff)

def draw_icon_battery_low(x, y):
    for i in range(3):
        display_proxy.rect(x + i, y + i, 28 - 2*i, 16 - 2*i, 0x00)
    display_proxy.fill_rect(x + 28, y + 4, 3, 8, 0x00)
    display_proxy.fill_rect(x + 4, y + 4, 5, 8, 0x00)

def draw_tile(tile_x, tile_y, pot):
    w, h = POT_W, POT_H

    display_proxy.fill_rect(tile_x, tile_y, w, h, 0xff)

    if pot['is_brewing'] == 1 and pot['conn'] == 0:
        for i in range(5):
            display_proxy.rect(tile_x + i, tile_y + i, w - 2*i, h - 2*i, 0x00)

    carafe_x = tile_x + (w - 135) // 2
    carafe_y = tile_y + 20
    if pot['conn'] == 1:
        fb_nowifi = framebuf.FrameBuffer(bytearray(sprites.no_wifi), 135, 162, framebuf.MONO_HLSB)
        display_proxy.blit(fb_nowifi, carafe_x, carafe_y)
    else:
        if pot['is_brewing'] == 1:
            category = 'kocht'
        elif pot['fill'] > 0:
            if pot['steam_level'] == 0:
                category = 'kalt'
            elif pot['steam_level'] == 1:
                category = 'steam1'
            elif pot['steam_level'] == 2:
                category = 'steam2'
            elif pot['steam_level'] == 3:
                category = 'steam3'
            else:
                category = 'fill'
        else:
            category = 'fill'
            
        sprite_data = sprites.sheet[category][pot['fill']]
        fb_sprite = framebuf.FrameBuffer(bytearray(sprite_data), 135, 162, framebuf.MONO_HLSB)
        display_proxy.blit(fb_sprite, carafe_x, carafe_y)
    
    display_proxy.hline(tile_x + 10, tile_y + 215, w - 20, 0x00)
    display_proxy.fill_rect(tile_x + 5, tile_y + 225, w - 10, 55, 0xff)
    
    Writer.set_textpos(display_proxy, tile_y + 240, tile_x + 20)
    
    if pot['conn'] == 1:
        text_writer.printstring("Offline")
    elif pot['fill'] == 0:
        text_writer.printstring("Leer")
    elif pot['is_brewing'] == 1:
        text_writer.printstring("Kocht...")
    else:
        if pot['age_mins'] == 0:
            text_writer.printstring("Gerade eben")
        elif pot['age_mins'] < 60:
            text_writer.printstring(f"Vor {pot['age_mins']} Min.")
        elif pot['age_mins'] < 120:
            text_writer.printstring("Vor > 1h")
        elif pot['age_mins'] < 180:
            text_writer.printstring("Vor > 2h")
        elif pot['age_mins'] < 240:
            text_writer.printstring("Vor > 3h")
        else:
            text_writer.printstring("Vor > 4h")
    
    badge_x = tile_x + 130
    badge_y = tile_y + 240
    
    if pot['batt'] == 1:
        draw_icon_battery_low(badge_x, badge_y - 22) 

    if pot['conn'] == 1:
        for py in range(tile_y , tile_y + h ):
            start_x = tile_x if py % 2 == 0 else tile_x + 1
            for px in range(start_x, tile_x + w , 2):
                display_proxy.pixel(px, py, 0xff)

def text_width(s):
    w = 0
    for c in s:
        w += font_text.get_ch(c)[2]
    return w

def draw_text_ink(s, x, y, bold=True, split_x=None):
    # split_x: links davon liegt schwarzer Balkenfuellung -> weiße Schrift,
    # rechts davon weisser Hintergrund -> schwarze Schrift.
    for c in s:
        glyph, ch_h, ch_w = font_text.get_ch(c)
        bpr = (ch_w + 7) // 8
        for row in range(ch_h):
            for col in range(ch_w):
                if glyph[row * bpr + col // 8] & (1 << (7 - (col % 8))):
                    base_x = x + col
                    py = y + row
                    for dx in ((0, 1) if bold else (0,)):
                        px = base_x + dx
                        if split_x is not None and px < split_x:
                            display_proxy.pixel(px, py, 0xff)
                        else:
                            display_proxy.pixel(px, py, 0x00)
        x += ch_w

def set_round_corners(x, y, w, h, r, color):
    r2 = r * r
    for dy in range(r):
        for dx in range(r):
            a = r - dx
            b = r - dy
            if a * a + b * b > r2:
                display_proxy.pixel(x + dx, y + dy, color)
                display_proxy.pixel(x + w - 1 - dx, y + dy, color)
                display_proxy.pixel(x + dx, y + h - 1 - dy, color)
                display_proxy.pixel(x + w - 1 - dx, y + h - 1 - dy, color)

def draw_supplies():
    display_proxy.fill_rect(SUPPLY_X, SUPPLY_Y, SUPPLY_W, SUPPLY_H, 0xff)

    bar_x = SUPPLY_X + 10
    bar_w = SUPPLY_W - 20
    bar_h = 38
    border = 4
    row_h = 94
    top = SUPPLY_Y + 4

    for i in range(3):
        row_y = top + i * row_h

        # Symbol links, Beschriftung rechts daneben
        icon_x = SUPPLY_X + 10
        display_proxy.blit(supply_icons[i], icon_x, row_y)
        draw_text_ink(SUPPLY_LINES[i], icon_x + 32 + 8, row_y + 6, True)

        # Balken mit abgerundeter Umrahmung
        bar_y = row_y + 38
        display_proxy.fill_rect(bar_x, bar_y, bar_w, bar_h, 0x00)
        set_round_corners(bar_x, bar_y, bar_w, bar_h, 6, 0xff)

        inner_x = bar_x + border
        inner_y = bar_y + border
        inner_w = bar_w - 2 * border
        inner_h = bar_h - 2 * border
        display_proxy.fill_rect(inner_x, inner_y, inner_w, inner_h, 0xff)
        set_round_corners(inner_x, inner_y, inner_w, inner_h, 3, 0x00)

        val = supplies_data[i]
        if val < 0:
            val = 0
        max_val = SUPPLY_MAX[i]
        if max_val <= 0:
            max_val = 100

        fill_w = inner_w * val // max_val
        if fill_w > inner_w:
            fill_w = inner_w
        if fill_w > 0:
            display_proxy.fill_rect(inner_x, inner_y, fill_w, inner_h, 0x00)

        # Tatsaechliche Anzahl mittig im Balken: invers zur jeweiligen
        # Balkenfarbe (weiss auf schwarzer Fuellung, schwarz auf weiss).
        num_str = str(val)
        nw = text_width(num_str)
        nx = bar_x + (bar_w - nw) // 2
        draw_text_ink(num_str, nx, inner_y + (inner_h - 18) // 2 - 1, True, inner_x + fill_w)

def update_display(coffee_pots):
    for i in range(3):
        x = POT_X0 + i * POT_PITCH
        draw_tile(x, POT_Y, coffee_pots[i])
    draw_supplies()

def draw_footer(last_update_text):
    display_proxy.fill_rect(0, 455, 800, 35, 0xff) 
    Writer.set_textpos(display_proxy, 455, 25)
    text_writer.printstring(f"Aktualisiert: {last_update_text}")
    
    dot_x_small = 312
    display_proxy.fill_rect(dot_x_small, 461, 3, 3, 0x00)
    display_proxy.fill_rect(dot_x_small, 469, 3, 3, 0x00)
    dither_erase_rect(25, 455, 775, 35)

def draw_header(time_str_spaced, date_str):
    display_proxy.fill_rect(0, 0, 800, 110, 0xff) 
    display_proxy.blit(logo_fb, 20, 20)
    
    Writer.set_textpos(display_proxy, 15, 580)
    clock_writer.printstring(time_str_spaced)
    
    dot_x = 676
    display_proxy.fill_rect(dot_x, 30, 10, 10, 0x00)
    display_proxy.fill_rect(dot_x, 50, 10, 10, 0x00)
    
    Writer.set_textpos(display_proxy, 80, 660)
    text_writer.printstring(date_str)
    
    display_proxy.hline(0, 110, 800, 0x00)

log("> var init")
current_hour = 12
current_min = 0
current_day = 1
current_month = 1
current_year = 2026

coffee_pots_data = [{'fill': 0, 'batt': 0, 'conn': 1, 'is_brewing': 0, 'steam_level': 0, 'age_mins': 0} for _ in range(4)]
supplies_data = [0, 0, 0]  # Kaffeebohnen, Milch, Kaffeefilter

last_ble_rx_ms = time.ticks_ms()
last_dup_log_ms = time.ticks_ms()
last_rejected_raw = None
last_rejected_log_ms = time.ticks_ms()
last_minute_tick = time.ticks_ms()
last_update_time = "Niemals"
last_full_refresh = -1
needs_display_update = False
last_processed_payload = b''

log("> var init complete")

# --- REFRESH LOGIK ---
def get_dirty_rect(old, new, width, height):
    """Bounding box of changed pixels, aligned to byte columns."""
    stride = width // 8
    xmin = stride
    xmax = -1
    ymin = height
    ymax = -1
    for y in range(height):
        off = y * stride
        row_min = stride
        row_max = -1
        for xb in range(stride):
            if old[off + xb] != new[off + xb]:
                if row_min == stride:
                    row_min = xb
                row_max = xb
        if row_max >= 0:
            if y < ymin:
                ymin = y
            ymax = y
            if row_min < xmin:
                xmin = row_min
            if row_max > xmax:
                xmax = row_max
    if ymax < 0:
        return None
    return (xmin * 8, ymin, (xmax - xmin + 1) * 8, ymax - ymin + 1)


def do_full_refresh():
    global last_full_refresh
    last_full_refresh = current_min
    log("=> Starte FULL REFRESH...")
    epd.init()
    display_proxy.fill(0xff)

    time_str = f"{current_hour:02d} {current_min:02d}"
    date_str = f"{current_day:02d}.{current_month:02d}.{current_year}"
    draw_header(time_str, date_str)
    update_display(coffee_pots_data)
    draw_footer(last_update_time)
    
    epd.display()
    epd.init_part()
    gc.collect()
    log("Full Refresh abgeschlossen.")

def do_partial_refresh():
    rect = get_dirty_rect(epd.buffer_old, epd.buffer_black, epd.width, epd.height)
    if rect is None:
        log("=> Keine Aenderung, kein Refresh.")
        return
    x, y, w, h = rect
    log(f"=> PARTIAL REFRESH: x={x} y={y} w={w} h={h}")
    epd.display_Partial(x, y, w, h)
    gc.collect()

# ==========================================
# APPLIKATIONS-SCHLEIFE
# ==========================================
log("> inital full refresh")
do_full_refresh()

try:
    while True:
        current_time_ms = time.ticks_ms()

        if rejected_flag:
            rejected_flag = False
            if (rejected_raw != last_rejected_raw or
                    time.ticks_diff(current_time_ms, last_rejected_log_ms) >= 2000):
                log(f"BLE RX abgelehnt addr={rejected_addr}: {rejected_raw}")
                last_rejected_raw = rejected_raw
                last_rejected_log_ms = current_time_ms
        
        # 1. Prüfen, ob NEUE BLE-Daten da sind
        if ble_update_flag:
            ble_update_flag = False
            
            if new_ble_data == last_processed_payload:
                if time.ticks_diff(current_time_ms, last_dup_log_ms) >= 5000:
                    log(f"BLE RX unveraendert ({len(new_ble_data)} B)")
                    last_dup_log_ms = current_time_ms
                continue
                
            last_processed_payload = new_ble_data
            last_ble_rx_ms = current_time_ms
            last_minute_tick = current_time_ms 
            
            log(f"BLE RX raw addr={rx_addr}: {new_ble_data}")
            
            if len(new_ble_data) < 15:
                log("FEHLER: Paket zu kurz!")
                continue

            temp_hour  = new_ble_data[0]
            temp_min   = new_ble_data[1]
            temp_day   = new_ble_data[2]
            temp_month = new_ble_data[3]
            temp_year  = struct.unpack('<H', new_ble_data[4:6])[0]

            if not (0 <= temp_hour <= 23) or not (0 <= temp_min <= 59) or \
               not (1 <= temp_day <= 31) or not (1 <= temp_month <= 12) or \
               not (2024 <= temp_year <= 2100):
                log(f"FEHLER: Unplausible Zeit empfangen. Paket verworfen!")
                continue

            rtc.datetime((temp_year, temp_month, temp_day, 0,
                          temp_hour, temp_min, 0, 0))
            current_hour  = temp_hour
            current_min   = temp_min
            current_day   = temp_day
            current_month = temp_month
            current_year  = temp_year

            time_str = f"{current_hour:02d} {current_min:02d}"
            date_str = f"{current_day:02d}.{current_month:02d}.{current_year}"
            
            n_pots = new_ble_data[6]
            if n_pots > 4:
                continue
            
            kannen_payload = new_ble_data[7:15]
            temp_coffee_pots = []
            daten_sind_valide = True
            
            for i in range(0, 8, 2):
                raw_kann_bytes = kannen_payload[i:i+2]
                val = struct.unpack('<H', raw_kann_bytes)[0]
                
                fill        = (val >> 0) & 0x07
                batt        = (val >> 3) & 0x01
                conn        = (val >> 4) & 0x01
                is_brewing  = (val >> 5) & 0x01
                steam_level = (val >> 6) & 0x03
                age_mins    = (val >> 8) & 0xFF
                
                if fill > 6:
                    log(f"FEHLER: Unplausible Daten Kanne {i//2 + 1}. Paket verworfen!")
                    daten_sind_valide = False
                    break
                
                temp_coffee_pots.append({
                    'fill':        fill,
                    'batt':        batt,
                    'conn':        conn,
                    'is_brewing':  is_brewing,
                    'steam_level': steam_level,
                    'age_mins':    age_mins
                })
            
            if daten_sind_valide and len(temp_coffee_pots) == 4:
                coffee_pots_data = temp_coffee_pots
                if len(new_ble_data) >= 18:
                    supplies_data = [new_ble_data[15], new_ble_data[16], new_ble_data[17]]
                last_update_time = f"{date_str} {time_str} Uhr"
                needs_display_update = True

        # 2. Autonome Uhr: Taktet alle 60 Sekunden weiter
        elif time.ticks_diff(current_time_ms, last_minute_tick) >= 60000:
            last_minute_tick = current_time_ms
            current_min += 1
            if current_min >= 60:
                current_min = 0
                current_hour = (current_hour + 1) % 24
                log(f"Volle Stunde ({current_hour:02d}:00) - Führe Display-Wartung durch!")
            
            needs_display_update = True

        # 3. Zentrales Display-Rendering
        if needs_display_update:
            needs_display_update = False
            
            time_str = f"{current_hour:02d} {current_min:02d}"
            date_str = f"{current_day:02d}.{current_month:02d}.{current_year}"

            if current_hour >= 20 or current_hour < 6:
                if not is_sleeping:
                    log("Gehe in den Nachtschlaf...")
                    do_full_refresh()
                    epd.sleep()
                    is_sleeping = True
                continue

            if is_sleeping:
                log("Guten Morgen! Wache auf...")
                do_full_refresh()
                is_sleeping = False
                continue
            
            # Alle 30 Minuten Full Refresh
            if current_min % 30 == 0 and last_full_refresh != current_min:
                do_full_refresh()
            else:
                draw_header(time_str, date_str)
                update_display(coffee_pots_data)
                draw_footer(last_update_time)
                do_partial_refresh()
            
        time.sleep(0.1)

except KeyboardInterrupt:
    log("Beendet.")
    epd.sleep()