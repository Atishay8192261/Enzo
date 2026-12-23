# A clean Linux server for `enzo deploy` tests: systemd, sshd, a normal user "me" with sudo.
FROM debian:trixie-slim
ARG KEY
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      systemd systemd-sysv dbus dbus-user-session libpam-systemd openssh-server curl ca-certificates \
      procps sudo && rm -rf /var/lib/apt/lists/*
RUN useradd -m -s /bin/bash me && mkdir -p /home/me/.ssh && echo "$KEY" > /home/me/.ssh/authorized_keys && \
    chown -R me:me /home/me/.ssh && chmod 700 /home/me/.ssh && chmod 600 /home/me/.ssh/authorized_keys && \
    echo "me ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/me && systemctl enable ssh && \
    systemctl mask getty@tty1.service console-getty.service
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
