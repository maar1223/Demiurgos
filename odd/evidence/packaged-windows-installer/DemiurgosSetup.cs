using System;
using System.IO;
using System.Diagnostics;

class Program
{
    static void RunCommand(string file, string args)
    {
        var psi = new ProcessStartInfo(file, args);
        psi.UseShellExecute = false;
        using (var p = Process.Start(psi))
        {
            p.WaitForExit();
            if (p.ExitCode != 0) throw new Exception(file + " failed with exit code " + p.ExitCode);
        }
    }

    static int Main(string[] args)
    {
        string temp = null;
        try
        {
            string exe = Process.GetCurrentProcess().MainModule.FileName;
            long length = new FileInfo(exe).Length;
            if (length < 16) throw new Exception("invalid executable");
            byte[] footer = new byte[16];
            using (var fs = new FileStream(exe, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                fs.Seek(-16, SeekOrigin.End);
                fs.Read(footer, 0, 16);
            }
            string magic = System.Text.Encoding.ASCII.GetString(footer, 8, 8);
            if (magic != "DMGSFX01") throw new Exception("payload footer missing");
            long payloadLength = 0;
            for (int i = 0; i < 8; i++) payloadLength |= ((long)footer[i]) << (8 * i);
            long payloadStart = length - 16 - payloadLength;
            if (payloadStart < 0 || payloadLength <= 0) throw new Exception("invalid payload length");

            temp = Path.Combine(Path.GetTempPath(), "DemiurgosInstaller-" + Guid.NewGuid().ToString("N").Substring(0, 8));
            Directory.CreateDirectory(temp);
            string zip = Path.Combine(temp, "payload.zip");
            string payloadDir = Path.Combine(temp, "payload");
            Directory.CreateDirectory(payloadDir);

            Console.WriteLine("[Demiurgos] Preparando componentes...");
            using (var src = new FileStream(exe, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (var dst = new FileStream(zip, FileMode.Create, FileAccess.Write))
            {
                src.Seek(payloadStart, SeekOrigin.Begin);
                byte[] buffer = new byte[1024 * 1024];
                long left = payloadLength;
                while (left > 0)
                {
                    int want = (int)Math.Min((long)buffer.Length, left);
                    int read = src.Read(buffer, 0, want);
                    if (read <= 0) throw new Exception("payload truncated");
                    dst.Write(buffer, 0, read);
                    left -= read;
                }
            }

            RunCommand("tar.exe", "-xf \"" + zip + "\" -C \"" + payloadDir + "\"");
            string script = Path.Combine(payloadDir, "install-offline.ps1");
            if (!File.Exists(script)) throw new Exception("install script missing");

            var psi = new ProcessStartInfo("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\" -PayloadDir \"" + payloadDir + "\"");
            psi.UseShellExecute = false;
            int code;
            using (var p = Process.Start(psi))
            {
                p.WaitForExit();
                code = p.ExitCode;
            }
            if (code == 0)
            {
                Console.WriteLine("[Demiurgos] Instalacion completada.");
            }
            else
            {
                Console.WriteLine("[Demiurgos] La instalacion fallo (codigo " + code + ").");
            }
            if (Environment.GetEnvironmentVariable("DEMIURGOS_NO_PAUSE") != "1")
            {
                Console.WriteLine("Presiona Enter para cerrar...");
                Console.ReadLine();
            }
            if (code == 0)
            {
                try { Directory.Delete(temp, true); } catch { }
            }
            else
            {
                Console.WriteLine("Archivos temporales: " + temp);
            }
            return code;
        }
        catch (Exception ex)
        {
            Console.WriteLine("ERROR: " + ex.Message);
            if (temp != null) Console.WriteLine("Archivos temporales: " + temp);
            if (Environment.GetEnvironmentVariable("DEMIURGOS_NO_PAUSE") != "1")
            {
                Console.WriteLine("Presiona Enter para cerrar...");
                Console.ReadLine();
            }
            return 1;
        }
    }
}
