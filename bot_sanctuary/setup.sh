#!/bin/bash
set -euo pipefail

docker_check()
{
    local target_container="${1:-}"
    if docker inspect "${target_container}" >/dev/null 2>&1; then
        return 0
    else
        return 1
    fi
}

stop_docker()
{
    target_container="${1:-}"
    if docker inspect "$target_container" >/dev/null 2>&1; then
        status=$(docker inspect -f '{{.State.Status}}' "$target_container")

        if [[ "$status" == "running" || "$status" == "restarting" ]]; then
            echo "SYSTEM: $target_container stopping..."
            docker stop "$target_container"

            attempts=0
            max_attempts=60
            while (( attempts < max_attempts )); do
                current_state=$(docker inspect -f '{{.State.Status}}' "$target_container")
                [[ "$current_state" == "exited" ]] && break
                sleep 2
                ((attempts++))
            done

            echo "SYSTEM: $target_container stopped."
        fi
    else
        echo "Skip: Docker container $target_container do not exist."
    fi
}

docker_network_check()
{
    if docker network inspect "${CHATBOT_NETWORK_NAME}" >/dev/null 2>&1; then
        echo "Network '${CHATBOT_NETWORK_NAME}' already exists."
    else
        docker network create "${CHATBOT_NETWORK_NAME}"
        echo "Created network '${CHATBOT_NETWORK_NAME}'"
    fi
}

bs_prod_build_docker()
{
    # Docker to build all from <project>/bot_sanctuary
    docker build -f Dockerfile.prod -t "${CHATBOT_BOT_SANCTUARY_PROD_IMAGE_NAME}:${CHATBOT_BOT_SANCTUARY_PROD_VERSION}" .
}

bs_dev_build_docker()
{
    # Docker to build all from <project>/bot_sanctuary
    docker build -f Dockerfile.dev -t "${CHATBOT_BOT_SANCTUARY_DEV_IMAGE_NAME}" .
}

# Creates bot_directory if it is missing, and gives everything in it to the container's user.
bs_set_bot_directory_owner()
{
    local bot_directory="${1}"
    # Matches APP_UID and APP_GID in the Dockerfiles.
    local owner_uid=1000
    local owner_gid=1000

    if [[ ! -d "${bot_directory}/claude" ]]; then
        mkdir -p "${bot_directory}/claude" 2>/dev/null || sudo mkdir -p "${bot_directory}/claude"
    fi

    if [[ -n "$(find "${bot_directory}" \( ! -uid "${owner_uid}" -o ! -gid "${owner_gid}" \) -print -quit)" ]]; then
        echo "SYSTEM: sudo is required to change the owner of ${bot_directory}"
        sudo chown -R "${owner_uid}:${owner_gid}" "${bot_directory}"
    fi
}

bs_dev_run_docker()
{
    local dev_path="${1:-}"
    if [[ -n "${dev_path}" ]]; then
        bs_set_bot_directory_owner "${dev_path}/bot_directory"
    fi
    bs_dev_remove_docker
    docker_network_check
    if [[ -n "${dev_path}" ]]; then
        echo "Exposed bot_sanctuary_application."
        docker run -d \
            --stop-timeout 90 \
            --name "${CHATBOT_BOT_SANCTUARY_DEV_CONTAINER_NAME}" \
            --network "${CHATBOT_NETWORK_NAME}" \
            -e "Q_USER=${CHATBOT_RABBITMQ_USERNAME}" \
            -e "Q_PASSWORD=${CHATBOT_RABBITMQ_PASSWORD}" \
            -e "LLM_CHAT_TYPE=${CHATBOT_LLM_CHAT_TYPE}" \
            -e "LLM_ARCHITECT_TYPE=${CHATBOT_LLM_ARCHITECT_TYPE}" \
            -e "LLM_CODER_TYPE=${CHATBOT_LLM_CODER_TYPE}" \
            -e "LLM_REVIEW_TYPE=${CHATBOT_LLM_REVIEW_TYPE}" \
            -e "LLM_DOCUMENTATION_TYPE=${CHATBOT_LLM_DOCUMENTATION_TYPE}" \
            -e "LLM_CLAUDE_ACCESS_TYPE=${CHATBOT_LLM_CLAUDE_ACCESS_TYPE}" \
            -e "LLM_CLAUDE_TOKEN=${CHATBOT_LLM_CLAUDE_TOKEN}" \
            -e "LLM_CODEX_ACCESS_TYPE=${CHATBOT_LLM_CODEX_ACCESS_TYPE}" \
            -e "LLM_CODEX_TOKEN=${CHATBOT_LLM_CODEX_TOKEN}" \
            -e "LLM_DEEPSEEK_ACCESS_TYPE=${CHATBOT_LLM_DEEPSEEK_ACCESS_TYPE}" \
            -e "LLM_DEEPSEEK_TOKEN=${CHATBOT_LLM_DEEPSEEK_TOKEN}" \
            -e "LLM_QWEN_ACCESS_TYPE=${CHATBOT_LLM_QWEN_ACCESS_TYPE}" \
            -e "LLM_QWEN_TOKEN=${CHATBOT_LLM_QWEN_TOKEN}" \
            -e "GIT_HOSTS=${CHATBOT_GIT_HOSTS}" \
            -e "TELEGRAM_BOT_NAME=${CHATBOT_NAME}" \
            -e "SMTP_ENABLE_MAILER=${CHATBOT_SMTP_ENABLE_MAILER}" \
            -e "SMTP_FORCE_SSL=${CHATBOT_SMTP_FORCE_SSL}" \
            -e "SMTP_AUTH_TYPE=${CHATBOT_SMTP_AUTH_TYPE}" \
            -e "SMTP_SKIP_TLS=${CHATBOT_SMTP_SKIP_TLS}" \
            -e "SMTP_HOST=${CHATBOT_SMTP_HOST}" \
            -e "SMTP_PORT=${CHATBOT_SMTP_PORT}" \
            -e "SMTP_FROM_EMAIL=${CHATBOT_SMTP_FROM_EMAIL}" \
            -e "SMTP_TO_EMAIL=${CHATBOT_SMTP_TO_EMAIL}" \
            -e "SMTP_USERNAME=${CHATBOT_SMTP_USERNAME}" \
            -e "SMTP_PASSWORD=${CHATBOT_SMTP_PASSWORD}" \
            -e "DB_DATABASE=${CHATBOT_POSTGRES_DATABASE}" \
            -e "DB_USER=${CHATBOT_POSTGRES_USERNAME}" \
            -e "DB_PASSWORD=${CHATBOT_POSTGRES_PASSWORD}" \
            -v "${dev_path}/bot_sanctuary_application:/bot_sanctuary/bot_sanctuary_application" \
            -v "${dev_path}/bot_directory/claude:/home/bot_sanctuary_usr/.claude" \
            "${CHATBOT_BOT_SANCTUARY_DEV_IMAGE_NAME}"
    else
        docker run -d \
            --stop-timeout 90 \
            --name "${CHATBOT_BOT_SANCTUARY_DEV_CONTAINER_NAME}" \
            --network "${CHATBOT_NETWORK_NAME}" \
            -e "Q_USER=${CHATBOT_RABBITMQ_USERNAME}" \
            -e "Q_PASSWORD=${CHATBOT_RABBITMQ_PASSWORD}" \
            -e "LLM_CHAT_TYPE=${CHATBOT_LLM_CHAT_TYPE}" \
            -e "LLM_ARCHITECT_TYPE=${CHATBOT_LLM_ARCHITECT_TYPE}" \
            -e "LLM_CODER_TYPE=${CHATBOT_LLM_CODER_TYPE}" \
            -e "LLM_REVIEW_TYPE=${CHATBOT_LLM_REVIEW_TYPE}" \
            -e "LLM_DOCUMENTATION_TYPE=${CHATBOT_LLM_DOCUMENTATION_TYPE}" \
            -e "LLM_CLAUDE_ACCESS_TYPE=${CHATBOT_LLM_CLAUDE_ACCESS_TYPE}" \
            -e "LLM_CLAUDE_TOKEN=${CHATBOT_LLM_CLAUDE_TOKEN}" \
            -e "LLM_CODEX_ACCESS_TYPE=${CHATBOT_LLM_CODEX_ACCESS_TYPE}" \
            -e "LLM_CODEX_TOKEN=${CHATBOT_LLM_CODEX_TOKEN}" \
            -e "LLM_DEEPSEEK_ACCESS_TYPE=${CHATBOT_LLM_DEEPSEEK_ACCESS_TYPE}" \
            -e "LLM_DEEPSEEK_TOKEN=${CHATBOT_LLM_DEEPSEEK_TOKEN}" \
            -e "LLM_QWEN_ACCESS_TYPE=${CHATBOT_LLM_QWEN_ACCESS_TYPE}" \
            -e "LLM_QWEN_TOKEN=${CHATBOT_LLM_QWEN_TOKEN}" \
            -e "GIT_HOSTS=${CHATBOT_GIT_HOSTS}" \
            -e "TELEGRAM_BOT_NAME=${CHATBOT_NAME}" \
            -e "SMTP_ENABLE_MAILER=${CHATBOT_SMTP_ENABLE_MAILER}" \
            -e "SMTP_FORCE_SSL=${CHATBOT_SMTP_FORCE_SSL}" \
            -e "SMTP_AUTH_TYPE=${CHATBOT_SMTP_AUTH_TYPE}" \
            -e "SMTP_SKIP_TLS=${CHATBOT_SMTP_SKIP_TLS}" \
            -e "SMTP_HOST=${CHATBOT_SMTP_HOST}" \
            -e "SMTP_PORT=${CHATBOT_SMTP_PORT}" \
            -e "SMTP_FROM_EMAIL=${CHATBOT_SMTP_FROM_EMAIL}" \
            -e "SMTP_TO_EMAIL=${CHATBOT_SMTP_TO_EMAIL}" \
            -e "SMTP_USERNAME=${CHATBOT_SMTP_USERNAME}" \
            -e "SMTP_PASSWORD=${CHATBOT_SMTP_PASSWORD}" \
            -e "DB_DATABASE=${CHATBOT_POSTGRES_DATABASE}" \
            -e "DB_USER=${CHATBOT_POSTGRES_USERNAME}" \
            -e "DB_PASSWORD=${CHATBOT_POSTGRES_PASSWORD}" \
            "${CHATBOT_BOT_SANCTUARY_DEV_IMAGE_NAME}"
    fi
}

bs_dev_remove_docker()
{
    stop_docker "${CHATBOT_BOT_SANCTUARY_DEV_CONTAINER_NAME}"
    if docker_check "${CHATBOT_BOT_SANCTUARY_DEV_CONTAINER_NAME}"; then
        docker rm "${CHATBOT_BOT_SANCTUARY_DEV_CONTAINER_NAME}"
    fi
}

bs_dev_access_docker()
{
    docker exec -it "${CHATBOT_BOT_SANCTUARY_DEV_CONTAINER_NAME}" sh
}

bs_dev_show_menu()
{
    local dev_path="${1:-}"
    echo "Select an option:"
    echo "[1] Build Docker Image and Run Container"
    echo "[2] Remove Docker Container"
    echo "[3] Access Docker Container Shell"
    echo "[Q] Quit"
    local setup_select
    read -rp "Select Task: " setup_select

    case "${setup_select}" in
    1)
        bs_dev_build_docker
        bs_dev_run_docker "${dev_path}"
        ;;
    2)
        bs_dev_remove_docker
        ;;
    3)
        bs_dev_access_docker
        ;;
    q|Q)
        exit 0
        ;;
    *)
        echo "Invalid selection.."
        exit 1
        ;;
    esac
}

# DISPLAY MENU ONLY FOR DIRECT EXECUTION.
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    config_path="../config.ini"
    if [[ -f "${config_path}" ]]; then
        script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
        echo "NOTICE: ${script_dir}"

        source "${config_path}"
        bs_dev_show_menu "${script_dir}"
    else
        echo "NOTICE: ${config_path} not found."
    fi
fi
