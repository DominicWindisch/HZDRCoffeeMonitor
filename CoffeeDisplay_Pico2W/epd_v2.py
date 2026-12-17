# *****************************************************************************
# * | File        :      epd_v2.py
# * | Function    :      Electronic paper driver, Waveshare 7.5" pure B/W
# * |                 (800 x 480, UC8179/GD7965-compatible)
# * | Based on     :      Waveshare Pico_ePaper-7.5 driver
# * -----------------------------------------------------------------------------
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from machine import Pin, SPI
import framebuf
import utime

# Display resolution
EPD_WIDTH       = 800
EPD_HEIGHT      = 480

RST_PIN         = 12
DC_PIN          = 8
CS_PIN          = 9
BUSY_PIN        = 13


class EPD_7in5:
    def __init__(self):
        self.reset_pin = Pin(RST_PIN, Pin.OUT)

        self.busy_pin = Pin(BUSY_PIN, Pin.IN, Pin.PULL_UP)
        self.cs_pin = Pin(CS_PIN, Pin.OUT)
        self.width = EPD_WIDTH
        self.height = EPD_HEIGHT

        self.spi = SPI(1)
        # 8 MHz: 48 kB full-frame transfer in ~50 ms, still within panel limits.
        self.spi.init(baudrate=8_000_000)
        self.dc_pin = Pin(DC_PIN, Pin.OUT)

        # Current frame drawn by the application (raw: 0 = black, 1 = white).
        self.buffer_black = bytearray(self.height * self.width // 8)
        # Last frame actually shown on the panel; used for diffing + old RAM.
        self.buffer_old = bytearray(self.height * self.width // 8)

        self.imageblack = framebuf.FrameBuffer(
            self.buffer_black, self.width, self.height, framebuf.MONO_HLSB
        )
        self.init()

    def digital_write(self, pin, value):
        pin.value(value)

    def digital_read(self, pin):
        return pin.value()

    def delay_ms(self, delaytime):
        utime.sleep(delaytime / 1000.0)

    def spi_writebyte(self, data):
        self.spi.write(bytearray(data))

    def module_exit(self):
        self.digital_write(self.reset_pin, 0)

    # Hardware reset
    def reset(self):
        self.digital_write(self.reset_pin, 1)
        self.delay_ms(50)
        self.digital_write(self.reset_pin, 0)
        self.delay_ms(2)
        self.digital_write(self.reset_pin, 1)
        self.delay_ms(50)

    def send_command(self, command):
        self.digital_write(self.dc_pin, 0)
        self.digital_write(self.cs_pin, 0)
        self.spi_writebyte([command])
        self.digital_write(self.cs_pin, 1)

    def send_data(self, data):
        self.digital_write(self.dc_pin, 1)
        self.digital_write(self.cs_pin, 0)
        self.spi_writebyte([data])
        self.digital_write(self.cs_pin, 1)

    def send_data1(self, buf):
        self.digital_write(self.dc_pin, 1)
        self.digital_write(self.cs_pin, 0)
        if isinstance(buf, (bytes, bytearray, memoryview)):
            self.spi.write(buf)
        else:
            self.spi.write(bytearray(buf))
        self.digital_write(self.cs_pin, 1)

    def WaitUntilIdle(self):
        # Maximal 15 Sekunden (750 * 20 ms) warten.
        timeout = 750
        while self.digital_read(self.busy_pin) == 0 and timeout > 0:
            self.delay_ms(20)
            timeout -= 1
        self.delay_ms(20)

    def TurnOnDisplay(self):
        self.send_command(0x12)  # DISPLAY REFRESH
        self.delay_ms(100)       # necessary, 200 us at least
        self.WaitUntilIdle()

    # --- Full refresh initialization -------------------------------------
    def init(self):
        self.reset()

        self.send_command(0x06)      # Booster Soft Start
        self.send_data(0x17)
        self.send_data(0x17)
        self.send_data(0x28)
        self.send_data(0x17)

        self.send_command(0x01)      # POWER SETTING
        self.send_data(0x07)
        self.send_data(0x07)         # VGH=20V, VGL=-20V
        self.send_data(0x28)         # VDH=15V
        self.send_data(0x17)         # VDL=-15V

        self.send_command(0x04)      # POWER ON
        self.delay_ms(100)
        self.WaitUntilIdle()

        self.send_command(0x00)      # PANEL SETTING: B/W, LUT from OTP
        self.send_data(0x1F)

        self.send_command(0x61)      # TRES: 800 x 480
        self.send_data(0x03)
        self.send_data(0x20)
        self.send_data(0x01)
        self.send_data(0xE0)

        self.send_command(0x15)
        self.send_data(0x00)

        self.send_command(0x50)      # VCOM AND DATA INTERVAL SETTING
        self.send_data(0x10)
        self.send_data(0x07)

        self.send_command(0x60)      # TCON SETTING
        self.send_data(0x22)
        return 0

    def init_Fast(self):
        self.reset()

        self.send_command(0x00)
        self.send_data(0x1F)

        self.send_command(0x50)
        self.send_data(0x10)
        self.send_data(0x07)

        self.send_command(0x04)
        self.delay_ms(100)
        self.WaitUntilIdle()

        self.send_command(0x06)
        self.send_data(0x27)
        self.send_data(0x27)
        self.send_data(0x18)
        self.send_data(0x17)

        self.send_command(0xE0)
        self.send_data(0x02)
        self.send_command(0xE5)
        self.send_data(0x5A)
        return 0

    # --- Partial refresh initialization ----------------------------------
    def init_part(self):
        self.reset()

        self.send_command(0x00)      # PANEL SETTING: B/W
        self.send_data(0x1F)

        self.send_command(0x04)      # POWER ON
        self.delay_ms(100)
        self.WaitUntilIdle()

        self.send_command(0xE0)
        self.send_data(0x02)
        self.send_command(0xE5)
        self.send_data(0x6E)         # Partial LUT from OTP (temperature)
        return 0

    # --- Data transfer helpers -------------------------------------------
    def _send_window(self, buf, invert, xb, y, w_bytes, h):
        """Send a byte-aligned window from a row-major 800px framebuffer."""
        stride = self.width // 8
        row = bytearray(w_bytes)
        self.digital_write(self.dc_pin, 1)
        self.digital_write(self.cs_pin, 0)
        for yy in range(y, y + h):
            off = yy * stride + xb
            if invert:
                for i in range(w_bytes):
                    row[i] = 0xFF ^ buf[off + i]
            else:
                for i in range(w_bytes):
                    row[i] = buf[off + i]
            self.spi.write(row)
        self.digital_write(self.cs_pin, 1)

    # --- Display updates --------------------------------------------------
    def Clear(self):
        size = self.height * self.width // 8
        chunk_size = 2000
        white = b'\xff' * chunk_size
        black = b'\x00' * chunk_size

        self.send_command(0x10)
        for _ in range(size // chunk_size):
            self.send_data1(white)
        self.send_command(0x13)
        for _ in range(size // chunk_size):
            self.send_data1(black)
        self.TurnOnDisplay()

        # Panel is white now; keep software old-buffer consistent.
        for off in range(0, size, chunk_size):
            self.buffer_old[off:off + chunk_size] = white

    def display(self):
        """Full refresh of self.buffer_black."""
        # 0x10: raw image (0 = black, 1 = white)
        self.send_command(0x10)
        self.send_data1(self.buffer_black)

        # 0x13: inverted image (1 = black, 0 = white) on pure-BW panel
        self.send_command(0x13)
        self._send_window(self.buffer_black, True, 0, 0, self.width // 8, self.height)

        self.TurnOnDisplay()
        self.buffer_old[:] = self.buffer_black

    def display_Partial(self, x, y, w, h):
        """Partial refresh of rectangle (x, y, w, h) from self.buffer_black.

        x is aligned down/up to a byte boundary.  Both the previous image
        (0x10) and the new image (0x13) are supplied for the window, so the
        controller always has a defined base even after reset/partial init.
        Both RAMs are written in raw polarity in partial mode.
        """
        # Clamp and byte-align horizontally.
        x0 = max(0, x) // 8 * 8
        x1 = min(self.width, x + w)
        x1 = (x1 + 7) // 8 * 8
        if x1 > self.width:
            x1 = self.width
        y0 = max(0, y)
        y1 = min(self.height, y + h)

        if x1 <= x0 or y1 <= y0:
            return

        xb = x0 // 8
        w_bytes = (x1 - x0) // 8
        win_h = y1 - y0

        # N2OCP (0xA9): controller copies new to old after refresh.
        self.send_command(0x50)
        self.send_data(0xA9)
        self.send_data(0x07)

        self.send_command(0x91)  # Partial In
        self.send_command(0x90)  # Partial window
        self.send_data(x0 // 256)
        self.send_data(x0 % 256)
        self.send_data((x1 - 1) // 256)
        self.send_data((x1 - 1) % 256)
        self.send_data(y0 // 256)
        self.send_data(y0 % 256)
        self.send_data((y1 - 1) // 256)
        self.send_data((y1 - 1) % 256)
        self.send_data(0x01)

        # Previous image -> 0x10, new image -> 0x13.
        # In partial mode both RAMs use the same polarity (raw: 0 = black,
        # 1 = white).  Only the full-refresh path inverts 0x13.
        self.send_command(0x10)
        self._send_window(self.buffer_old, False, xb, y0, w_bytes, win_h)
        self.send_command(0x13)
        self._send_window(self.buffer_black, False, xb, y0, w_bytes, win_h)

        self.send_command(0x12)
        self.delay_ms(100)
        self.WaitUntilIdle()
        self.send_command(0x92)  # Partial Out

        self.buffer_old[:] = self.buffer_black

    def sleep(self):
        self.send_command(0x50)
        self.send_data(0xF7)
        self.send_command(0x02)  # power off
        self.WaitUntilIdle()
        self.send_command(0x07)  # deep sleep
        self.send_data(0xA5)


# Compatibility aliases (old code used the BWR class name).
EPD_7in5_BW = EPD_7in5
EPD_7in5_B = EPD_7in5
