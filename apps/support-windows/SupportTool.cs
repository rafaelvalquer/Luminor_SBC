using System;
using System.Drawing;
using System.Globalization;
using System.Linq;
using System.IO;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

internal sealed class SupportTool : Form
{
    private readonly TextBox challenge = new TextBox();
    private readonly TextBox response = new TextBox();
    private readonly Label status = new Label();

    [STAThread]
    public static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (args.Length == 0)
        {
            Application.Run(new SupportTool());
            return 0;
        }
        if (args.Length != 2 || args[0] != "--local-portal")
            return 1;

        try
        {
            Console.OutputEncoding = new UTF8Encoding(false);
            var value = Console.In.ReadLine();
            if (value == null)
                throw new InvalidOperationException("Informe o desafio SSH.");
            var proof = GenerateResponse(value, args[1], null, IntPtr.Zero);
            if (proof == null)
                return 2;
            Console.Out.WriteLine(proof);
            return 0;
        }
        catch (InvalidOperationException error)
        {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
        catch (CryptographicException)
        {
            Console.Error.WriteLine("Falha ao usar a credencial. Verifique o token, PIN ou provisionamento.");
            return 1;
        }
    }

    private SupportTool()
    {
        Text = "Luminor | Suporte SSH";
        ClientSize = new Size(670, 405);
        MinimumSize = new Size(575, 420);
        Font = new Font("Segoe UI", 10F);

        var panel = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(24), ColumnCount = 1 };
        panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        panel.RowStyles.Add(new RowStyle(SizeType.Percent, 50F));
        panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        panel.RowStyles.Add(new RowStyle(SizeType.Percent, 50F));
        panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        Controls.Add(panel);

        panel.Controls.Add(new Label { AutoSize = true, Text = "Desafio exibido pelo SSH" });
        challenge.Multiline = true;
        challenge.MaxLength = 200;
        challenge.Dock = DockStyle.Fill;
        challenge.TextChanged += delegate { response.Clear(); status.Text = ""; };
        panel.Controls.Add(challenge);

        var generate = new Button { AutoSize = true, Text = "Gerar contrachave" };
        generate.Click += Generate;
        panel.Controls.Add(generate);

        panel.Controls.Add(new Label { AutoSize = true, Text = "Contrachave de uso único" });
        response.Multiline = true;
        response.ReadOnly = true;
        response.Dock = DockStyle.Fill;
        panel.Controls.Add(response);

        var copy = new Button { AutoSize = true, Text = "Copiar contrachave" };
        copy.Click += delegate {
            if (response.TextLength == 0)
                return;
            try { Clipboard.SetText(response.Text); }
            catch (System.Runtime.InteropServices.ExternalException) {
                status.Text = "Área de transferência ocupada. Selecione e copie a contrachave.";
            }
        };
        panel.Controls.Add(copy);
        status.AutoSize = true;
        panel.Controls.Add(status);
    }

    private void Generate(object sender, EventArgs args)
    {
        response.Clear();
        status.Text = "";
        var value = challenge.Text.Trim();
        try
        {
            var proof = GenerateResponse(value, Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "authority.cer"), this, Handle);
            if (proof != null)
            {
                response.Text = proof;
                status.Text = "Cole a resposta na sessão SSH que exibiu o desafio.";
            }
        }
        catch (InvalidOperationException error)
        {
            status.Text = error.Message;
        }
        catch (CryptographicException)
        {
            status.Text = "Falha ao usar a credencial. Verifique o token, PIN ou provisionamento.";
        }
    }

    private static string GenerateResponse(string value, string authorityPath, IWin32Window owner, IntPtr windowHandle)
    {
        string host = Validate(value);
        var nonce = value.Split('.')[3];
        int reference = 0;
        foreach (char character in nonce)
            reference = (reference * 33 + character) % 1000000;
        using (var authority = LoadAuthority(authorityPath))
        using (var store = new X509Store(StoreName.My, StoreLocation.CurrentUser))
        {
            store.Open(OpenFlags.ReadOnly | OpenFlags.OpenExistingOnly);
            var eligible = new X509Certificate2Collection();
            foreach (var cert in store.Certificates)
            {
                if (IsEligible(cert, authority))
                    eligible.Add(cert);
                else
                    cert.Dispose();
            }
            try
            {
                if (eligible.Count == 0)
                    throw new InvalidOperationException("Nenhuma credencial individual de suporte foi provisionada neste notebook.");
                var cert = eligible[0];
                if (eligible.Count > 1)
                {
                    var selected = X509Certificate2UI.SelectFromCollection(eligible, "Credencial Luminor",
                        "Selecione sua credencial individual de suporte.", X509SelectionFlag.SingleSelection, windowHandle);
                    if (selected.Count == 0)
                        return null;
                    cert = selected[0];
                }
                if (MessageBox.Show(owner,
                    "Confira a identidade do equipamento e da credencial antes de gerar a contrachave.\n\nReferência " +
                    reference.ToString("D6", CultureInfo.InvariantCulture) + "\n" + host + "\n\nCredencial: " +
                    cert.GetNameInfo(X509NameType.SimpleName, false),
                    "Confirmar equipamento", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK)
                    return null;
                using (var key = cert.GetECDsaPrivateKey() as ECDsaCng)
                {
                    Validate(value);
                    if (!IsProtected(key))
                        throw new InvalidOperationException("A credencial deve usar uma chave protegida por TPM ou smart card.");
                    var signature = key.SignData(Encoding.ASCII.GetBytes(value), HashAlgorithmName.SHA256);
                    if (signature.Length != 64)
                        throw new InvalidOperationException("Formato de assinatura incompatível.");
                    return "LSR1." + Base64Url(cert.RawData) + "." + Base64Url(signature);
                }
            }
            finally
            {
                foreach (var cert in eligible)
                    cert.Dispose();
            }
        }
    }

    internal static string Validate(string value)
    {
        var match = Regex.Match(value, @"\ALSC1\.([0-9a-f]{64})\.([0-9]{1,12})\.([A-Za-z0-9_-]{43})\z",
            RegexOptions.CultureInvariant);
        long issued;
        if (!match.Success || !long.TryParse(match.Groups[2].Value, NumberStyles.None, CultureInfo.InvariantCulture, out issued))
            throw new InvalidOperationException("Copie o bloco de desafio inteiro da sessão SSH.");
        long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        if (issued > now + 10 || now - issued >= 90)
            throw new InvalidOperationException("Desafio expirado ou relógio divergente. Inicie uma nova sessão.");
        return match.Groups[1].Value;
    }

    private static X509Certificate2 LoadAuthority(string path)
    {
        if (!File.Exists(path))
            throw new InvalidOperationException("A autoridade de suporte não foi instalada.");
        return new X509Certificate2(path);
    }

    private static bool IsEligible(X509Certificate2 cert, X509Certificate2 authority)
    {
        if (!cert.HasPrivateKey || cert.RawData.Length > 690 ||
            !cert.IssuerName.RawData.SequenceEqual(authority.SubjectName.RawData) ||
            cert.NotAfter.ToUniversalTime() <= DateTime.UtcNow || cert.NotBefore.ToUniversalTime() > DateTime.UtcNow ||
            cert.NotAfter - cert.NotBefore > TimeSpan.FromDays(7))
            return false;
        var usage = cert.Extensions.OfType<X509KeyUsageExtension>().FirstOrDefault();
        var purposes = cert.Extensions.OfType<X509EnhancedKeyUsageExtension>().FirstOrDefault();
        const string clientAuth = "1.3.6.1.5.5.7.3.2";
        if (usage == null || (usage.KeyUsages & X509KeyUsageFlags.DigitalSignature) == 0 ||
            purposes == null || !purposes.EnhancedKeyUsages.Cast<Oid>().Any(oid => oid.Value == clientAuth))
            return false;
        using (var chain = new X509Chain())
        {
            chain.ChainPolicy.ExtraStore.Add(authority);
            chain.ChainPolicy.ApplicationPolicy.Add(new Oid(clientAuth));
            chain.ChainPolicy.RevocationMode = X509RevocationMode.NoCheck;
            chain.ChainPolicy.UrlRetrievalTimeout = TimeSpan.FromMilliseconds(250);
            chain.ChainPolicy.VerificationFlags = X509VerificationFlags.AllowUnknownCertificateAuthority;
            return chain.Build(cert) && chain.ChainElements.Count == 2 &&
                chain.ChainElements[1].Certificate.RawData.SequenceEqual(authority.RawData);
        }
    }

    private static bool IsProtected(ECDsaCng signer)
    {
        if (signer == null || signer.KeySize != 256)
            return false;
        var key = signer.Key;
        string provider = key.Provider.Provider;
        return key.ExportPolicy == CngExportPolicies.None &&
            (provider == "Microsoft Platform Crypto Provider" || provider == "Microsoft Smart Card Key Storage Provider");
    }

    private static string Base64Url(byte[] value)
    {
        return Convert.ToBase64String(value).TrimEnd('=').Replace('+', '-').Replace('/', '_');
    }
}
