#define _GNU_SOURCE
#include <errno.h>
#include <signal.h>
#include <security/pam_appl.h>
#include <security/pam_modules.h>
#include <security/pam_ext.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <syslog.h>
#include <time.h>
#include <unistd.h>

#define HELPER "/usr/local/libexec/luminor-support-ssh"
#define RESPONSE_MAX 1023

/* The challenge is kept in this PAM conversation and discarded on every return. */
static int run_helper(const char *mode, const char *challenge, const char *answer,
                      char *output, size_t capacity)
{
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair) != 0)
        return -1;
    posix_spawn_file_actions_t actions;
    if (posix_spawn_file_actions_init(&actions) != 0) {
        close(pair[0]);
        close(pair[1]);
        return -1;
    }
    int result = posix_spawn_file_actions_adddup2(&actions, pair[1], STDIN_FILENO);
    if (result == 0)
        result = posix_spawn_file_actions_adddup2(&actions, pair[1], STDOUT_FILENO);
    char *const argv[] = { HELPER, (char *)mode, NULL };
    char *const environment[] = { NULL };
    pid_t child;
    if (result == 0)
        result = posix_spawn(&child, HELPER, &actions, NULL, argv, environment);
    posix_spawn_file_actions_destroy(&actions);
    close(pair[1]);
    if (result != 0) {
        close(pair[0]);
        return -1;
    }

    struct timeval timeout = { .tv_sec = 2 };
    if (setsockopt(pair[0], SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) != 0)
        result = -1;
    if (result == 0 && challenge != NULL) {
        char request[1280];
        int length = snprintf(request, sizeof(request), "%s\n%s\n", challenge, answer);
        if (length <= 0 || (size_t)length >= sizeof(request) ||
            send(pair[0], request, (size_t)length, MSG_NOSIGNAL) != length)
            result = -1;
        explicit_bzero(request, sizeof(request));
    }
    shutdown(pair[0], SHUT_WR);
    size_t used = 0;
    while (result == 0 && used + 1 < capacity) {
        ssize_t count = read(pair[0], output + used, capacity - used - 1);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0) {
            if (count < 0)
                result = -1;
            break;
        }
        used += (size_t)count;
    }
    close(pair[0]);
    int status;
    pid_t waited = 0;
    const struct timespec interval = { .tv_nsec = 10 * 1000 * 1000 };
    for (unsigned attempt = 0; attempt < 200 && waited <= 0; ++attempt) {
        waited = waitpid(child, &status, WNOHANG);
        if (waited == 0)
            nanosleep(&interval, NULL);
        if (waited < 0 && errno != EINTR)
            break;
    }
    if (waited == 0 || (waited < 0 && errno == EINTR)) {
        kill(child, SIGKILL);
        while (waitpid(child, &status, 0) < 0 && errno == EINTR) {
        }
        return -1;
    }
    if (result != 0 || waited != child || !WIFEXITED(status) ||
        WEXITSTATUS(status) != 0 || used == 0 || output[used - 1] != '\n')
        return -1;
    output[used - 1] = '\0';
    return 0;
}

PAM_EXTERN int pam_sm_authenticate(pam_handle_t *pam, int flags, int argc, const char **argv)
{
    (void)flags;
    (void)argc;
    (void)argv;
    const char *user = NULL;
    if (pam_get_user(pam, &user, NULL) != PAM_SUCCESS || user == NULL || strcmp(user, "root") != 0)
        return PAM_AUTH_ERR;

    struct timespec started, ended;
    char challenge[160];
    if (clock_gettime(CLOCK_MONOTONIC, &started) != 0 ||
        run_helper("challenge", NULL, NULL, challenge, sizeof(challenge)) != 0)
        return PAM_AUTH_ERR;

    unsigned reference = 0;
    const char *last_dot = strrchr(challenge, '.');
    if (last_dot == NULL)
        return PAM_AUTH_ERR;
    for (const unsigned char *p = (const unsigned char *)last_dot + 1; *p; ++p)
        reference = (reference * 33u + *p) % 1000000u;
    char *answer = NULL;
    if (pam_prompt(pam, PAM_PROMPT_ECHO_OFF, &answer,
                   "Suporte Luminor | Referência %06u\nCopie o desafio inteiro:\n%s\nContrachave Luminor: ",
                   reference, challenge) != PAM_SUCCESS)
        return PAM_AUTH_ERR;
    if (answer == NULL)
        return PAM_AUTH_ERR;
    char identity[80];
    size_t length = strnlen(answer, RESPONSE_MAX + 1);
    int verified = length > 0 && length <= RESPONSE_MAX && strpbrk(answer, "\r\n") == NULL &&
                   run_helper("verify", challenge, answer, identity, sizeof(identity)) == 0 &&
                   clock_gettime(CLOCK_MONOTONIC, &ended) == 0 &&
                   ended.tv_sec - started.tv_sec < 90;
    explicit_bzero(answer, length);
    free(answer);
    if (!verified)
        return PAM_AUTH_ERR;
    pam_syslog(pam, LOG_NOTICE, "acesso de suporte autorizado, certificado SHA-256=%s", identity);
    return PAM_SUCCESS;
}

PAM_EXTERN int pam_sm_setcred(pam_handle_t *pam, int flags, int argc, const char **argv)
{
    (void)pam;
    (void)flags;
    (void)argc;
    (void)argv;
    return PAM_SUCCESS;
}
