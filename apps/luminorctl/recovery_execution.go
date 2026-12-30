package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
)

const (
	recoveryDirectory = "/usr/lib/luminor/sbc/recovery"
	captureHelper     = recoveryDirectory + "/capture-unified-observability.py"
	restoreHelper     = recoveryDirectory + "/restore-unified-observability.py"
	recoveryScope     = "offline_debian13_qemu"
)

type recoveryResult struct {
	Schema    int    `json:"schema_version"`
	Operation string `json:"operation"`
	Scope     string `json:"scope"`
	Status    string `json:"status"`
	Reason    string `json:"reason,omitempty"`
	ExitCode  *int   `json:"executor_exit_code,omitempty"`
}

func recoveryPath(path string) bool {
	return filepath.IsAbs(path) && !strings.ContainsRune(path, 0)
}

func backupCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	if len(args) == 0 {
		return dependencyCommand(ctx, "backup", "Informe --archive-root e --output. Consulte --help.", args, out, errOut, asJSON)
	}
	return command(ctx, "backup", "--archive-root ABS --output ABS [--include-alpha]", args, out, errOut, asJSON, func(flags *flag.FlagSet) action {
		archive := flags.String("archive-root", "", "volume de arquivos frios")
		output := flags.String("output", "", "novo diretório privado para o snapshot")
		includeAlpha := flags.Bool("include-alpha", false, "incluir configuração Alpha e REGISTER quando instalado")
		return func(ctx context.Context, w io.Writer, jsonOutput bool) error {
			if !recoveryPath(*archive) || !recoveryPath(*output) {
				return usageError("informe --archive-root e --output com caminhos absolutos")
			}
			params := []string{*archive, *output}
			if *includeAlpha {
				params = append(params, "--include-alpha")
			}
			return executeRecovery(ctx, w, jsonOutput, "backup", captureHelper, params...)
		}
	})
}

func executeRecovery(ctx context.Context, out io.Writer, asJSON bool, operation, helper string, args ...string) error {
	report := recoveryResult{
		Schema: schemaVersion, Operation: operation, Scope: recoveryScope, Status: "unavailable",
	}
	switch {
	case ctx.Err() != nil:
		report.Status, report.Reason = "canceled", "Operação cancelada antes de iniciar."
	case runtime.GOOS != "linux" || os.Geteuid() != 0:
		report.Reason = "A operação exige root em um Debian 13 QEMU isolado."
	default:
		err := runBundledRecovery(ctx, helper, args)
		var failure *exec.ExitError
		switch {
		case err == nil:
			code := 0
			report.Status, report.ExitCode = "completed", &code
		case errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded):
			report.Status, report.Reason = "canceled", "Operação cancelada antes de iniciar."
		case errors.As(err, &failure):
			code := failure.ExitCode()
			report.Status, report.ExitCode = "failed", &code
			report.Reason = "O executor de recuperação encerrou com falha. Confira as pré-condições e o estado de recuperação antes de repetir."
		default:
			report.Reason = "O executor empacotado de recuperação não pôde ser iniciado."
		}
	}
	if asJSON {
		if err := emit(out, report); err != nil {
			return err
		}
	}
	if report.Reason != "" {
		return errors.New(report.Reason)
	}
	if !asJSON {
		label := "Backup concluído"
		switch operation {
		case "restore":
			label = "Restauração concluída"
		case "restore_recover":
			label = "Procedimento de recuperação concluído"
		}
		_, err := fmt.Fprintf(out, "%s no ambiente de recuperação offline.\n", label)
		return err
	}
	return nil
}

func runBundledRecovery(ctx context.Context, helper string, args []string) error {
	directory, err := os.Lstat(recoveryDirectory)
	if err != nil || !directory.IsDir() || !ownedBundleParent(directory) {
		return errors.New("diretório de executores indisponível")
	}
	file, err := os.Lstat(helper)
	if err != nil || !file.Mode().IsRegular() || !ownedBundleParent(file) {
		return errors.New("executor empacotado indisponível")
	}
	// A saída dos helpers pode incluir detalhes de configuração ou do PostgreSQL.
	// O CLI expõe apenas o resultado e o código de saída do executor.
	command := exec.Command("/usr/bin/python3", append([]string{"-IB", helper}, args...)...)
	command.Dir = "/"
	command.Env = []string{"PATH=/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL=C.UTF-8"}
	return runRecoveryProcess(ctx, command)
}
