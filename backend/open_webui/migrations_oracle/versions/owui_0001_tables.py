"""Oracle tables for the Open WebUI 0.14.1 baseline (upstream 7d2f4b9c1e60)."""

from alembic import op

revision = 'owui_0001'
down_revision = None
branch_labels = None
depends_on = None

# Frozen DDL. Future model changes require a new revision.
DDL = (
    """
    CREATE TABLE access_grant (
        id VARCHAR2(255 CHAR) NOT NULL,
        resource_type VARCHAR2(255 CHAR) NOT NULL,
        resource_id VARCHAR2(255 CHAR) NOT NULL,
        principal_type VARCHAR2(255 CHAR) NOT NULL,
        principal_id VARCHAR2(255 CHAR) NOT NULL,
        permission VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_access_grant_grant UNIQUE (resource_type, resource_id, principal_type, principal_id, permission)
    )
    """,
    """
    CREATE TABLE chat_view_state (
        user_id VARCHAR2(255 CHAR) NOT NULL,
        chat_id VARCHAR2(255 CHAR) NOT NULL,
        state CLOB NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (user_id, chat_id)
    )
    """,
    """
    CREATE TABLE notification (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        event_type VARCHAR2(255 CHAR) NOT NULL,
        event_key VARCHAR2(255 CHAR) NOT NULL,
        actor_type VARCHAR2(255 CHAR) NOT NULL,
        actor_id VARCHAR2(255 CHAR),
        resource_type VARCHAR2(255 CHAR),
        resource_id VARCHAR2(255 CHAR),
        object_type VARCHAR2(255 CHAR),
        object_id VARCHAR2(255 CHAR),
        data CLOB NOT NULL,
        seen_at NUMBER(19),
        read_at NUMBER(19),
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_notification_occurrence UNIQUE (user_id, event_key),
        CONSTRAINT ck_notification_resource CHECK ((resource_type IS NULL) = (resource_id IS NULL)),
        CONSTRAINT ck_notification_object CHECK ((object_type IS NULL) = (object_id IS NULL)),
        CONSTRAINT ck_notification_actor CHECK (actor_type IN ('user', 'system'))
    )
    """,
    """
    CREATE TABLE "user" (
        id VARCHAR2(255 CHAR) NOT NULL,
        email VARCHAR2(255 CHAR),
        username VARCHAR2(50 CHAR),
        role VARCHAR2(4000 CHAR),
        name VARCHAR2(4000 CHAR) NOT NULL,
        profile_image_url CLOB,
        profile_banner_image_url CLOB,
        bio CLOB,
        gender CLOB,
        date_of_birth DATE,
        timezone VARCHAR2(4000 CHAR),
        presence_state VARCHAR2(4000 CHAR),
        status_emoji VARCHAR2(4000 CHAR),
        status_message CLOB,
        status_expires_at NUMBER(19),
        info CLOB,
        variables CLOB,
        settings CLOB,
        oauth CLOB,
        scim CLOB,
        archived_at NUMBER(19),
        archived_by VARCHAR2(4000 CHAR),
        last_active_at NUMBER(19),
        updated_at NUMBER(19),
        created_at NUMBER(19),
        PRIMARY KEY (id),
        UNIQUE (email)
    )
    """,
    """
    CREATE TABLE api_key (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        key VARCHAR2(255 CHAR) NOT NULL,
        data CLOB,
        expires_at NUMBER(19),
        last_used_at NUMBER(19),
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        UNIQUE (key)
    )
    """,
    """
    CREATE TABLE "comment" (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        resource_type VARCHAR2(255 CHAR) NOT NULL,
        resource_id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        reply_to_id VARCHAR2(255 CHAR),
        content CLOB NOT NULL,
        target_type VARCHAR2(255 CHAR),
        target_id VARCHAR2(255 CHAR),
        meta CLOB,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        deleted_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE comment_reaction (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        comment_id VARCHAR2(255 CHAR) NOT NULL,
        name VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_comment_reaction UNIQUE (comment_id, user_id, name)
    )
    """,
    """
    CREATE TABLE automation (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        folder_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR) NOT NULL,
        data CLOB NOT NULL,
        state CLOB,
        meta CLOB,
        is_active SMALLINT NOT NULL,
        last_run_at NUMBER(19),
        next_run_at NUMBER(19),
        expires_at NUMBER(19),
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE automation_run (
        id VARCHAR2(255 CHAR) NOT NULL,
        automation_id VARCHAR2(255 CHAR) NOT NULL,
        chat_id VARCHAR2(255 CHAR),
        status VARCHAR2(4000 CHAR) NOT NULL,
        error CLOB,
        output CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE folder (
        id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        user_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR),
        items CLOB,
        meta CLOB,
        data CLOB,
        is_expanded SMALLINT,
        task_counter NUMBER(19) DEFAULT '0' NOT NULL,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE tag (
        id VARCHAR2(255 CHAR) NOT NULL,
        name VARCHAR2(255 CHAR),
        user_id VARCHAR2(255 CHAR) NOT NULL,
        meta CLOB,
        CONSTRAINT pk_id_user_id PRIMARY KEY (id, user_id)
    )
    """,
    """
    CREATE TABLE resource_tag (
        id VARCHAR2(255 CHAR) NOT NULL,
        resource_type VARCHAR2(255 CHAR) NOT NULL,
        resource_id VARCHAR2(255 CHAR) NOT NULL,
        tag_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_resource_tag UNIQUE (resource_type, resource_id, tag_id)
    )
    """,
    """
    CREATE TABLE chat (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        title CLOB,
        chat CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        share_id VARCHAR2(255 CHAR),
        archived SMALLINT,
        pinned SMALLINT,
        meta CLOB DEFAULT '{}',
        variables CLOB,
        folder_id VARCHAR2(255 CHAR),
        task_id VARCHAR2(255 CHAR),
        todos CLOB,
        summary CLOB,
        current_message_id VARCHAR2(255 CHAR),
        last_read_at NUMBER(19),
        timer_at NUMBER(19),
        PRIMARY KEY (id),
        UNIQUE (share_id)
    )
    """,
    """
    CREATE TABLE "file" (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        hash CLOB,
        filename CLOB,
        path CLOB,
        data CLOB,
        meta CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE "group" (
        parent_group_id VARCHAR2(255 CHAR),
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR),
        description CLOB,
        data CLOB,
        meta CLOB,
        permissions CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id),
        CONSTRAINT fk_group_parent FOREIGN KEY(parent_group_id) REFERENCES "group" (id) ON DELETE SET NULL
    )
    """,
    """
    CREATE TABLE channel (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        type VARCHAR2(4000 CHAR),
        name VARCHAR2(4000 CHAR),
        description CLOB,
        is_private SMALLINT,
        data CLOB,
        meta CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        updated_by CLOB,
        archived_at NUMBER(19),
        archived_by VARCHAR2(4000 CHAR),
        deleted_at NUMBER(19),
        deleted_by VARCHAR2(4000 CHAR),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE channel_member (
        id VARCHAR2(255 CHAR) NOT NULL,
        channel_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        app_id VARCHAR2(255 CHAR),
        role VARCHAR2(4000 CHAR),
        status VARCHAR2(4000 CHAR),
        is_active SMALLINT NOT NULL,
        is_channel_muted SMALLINT NOT NULL,
        is_channel_pinned SMALLINT NOT NULL,
        data CLOB,
        meta CLOB,
        invited_at NUMBER(19),
        invited_by VARCHAR2(4000 CHAR),
        joined_at NUMBER(19),
        left_at NUMBER(19),
        last_read_at NUMBER(19),
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id),
        CONSTRAINT ck_channel_member_identity CHECK ((user_id IS NULL) <> (app_id IS NULL)),
        CONSTRAINT uq_channel_member_app UNIQUE (channel_id, app_id)
    )
    """,
    """
    CREATE TABLE channel_webhook (
        id VARCHAR2(255 CHAR) NOT NULL,
        channel_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        name VARCHAR2(4000 CHAR) NOT NULL,
        profile_image_url CLOB,
        token CLOB NOT NULL,
        last_used_at NUMBER(19),
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE app (
        id VARCHAR2(255 CHAR) NOT NULL,
        slug VARCHAR2(255 CHAR) NOT NULL,
        name VARCHAR2(4000 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        is_active SMALLINT NOT NULL,
        data CLOB NOT NULL,
        api_key CLOB,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        UNIQUE (slug)
    )
    """,
    """
    CREATE TABLE artifact_history (
        id VARCHAR2(255 CHAR) NOT NULL,
        artifact_id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        snapshot CLOB NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        commit_message CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE resource_pin (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        resource_type VARCHAR2(255 CHAR) NOT NULL,
        resource_id VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_resource_pin UNIQUE (user_id, resource_type, resource_id)
    )
    """,
    """
    CREATE TABLE artifact (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        title CLOB NOT NULL,
        data CLOB NOT NULL,
        state CLOB,
        version_id VARCHAR2(255 CHAR),
        meta CLOB,
        folder_id VARCHAR2(255 CHAR),
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE auth_session (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        refresh_token_id VARCHAR2(255 CHAR),
        data CLOB NOT NULL,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        expires_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE auth (
        id VARCHAR2(255 CHAR) NOT NULL,
        email VARCHAR2(4000 CHAR),
        password CLOB,
        mfa CLOB,
        session_stamp CLOB,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE calendar (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        name VARCHAR2(4000 CHAR) NOT NULL,
        color CLOB,
        is_default SMALLINT NOT NULL,
        data CLOB,
        meta CLOB,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE calendar_event (
        id VARCHAR2(255 CHAR) NOT NULL,
        calendar_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        title CLOB NOT NULL,
        description CLOB,
        start_at NUMBER(19) NOT NULL,
        end_at NUMBER(19),
        all_day SMALLINT NOT NULL,
        rrule CLOB,
        color CLOB,
        location CLOB,
        data CLOB,
        meta CLOB,
        is_cancelled SMALLINT NOT NULL,
        alert_at NUMBER(19),
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE calendar_event_attendee (
        id VARCHAR2(255 CHAR) NOT NULL,
        event_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        status VARCHAR2(255 CHAR) NOT NULL,
        meta CLOB,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_event_attendee UNIQUE (event_id, user_id)
    )
    """,
    """
    CREATE TABLE canvas (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        title CLOB NOT NULL,
        data CLOB,
        meta CLOB,
        folder_id VARCHAR2(255 CHAR),
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE config (
        key VARCHAR2(255 CHAR) NOT NULL,
        value CLOB NOT NULL,
        updated_at NUMBER(19),
        PRIMARY KEY (key)
    )
    """,
    """
    CREATE TABLE feedback (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        version NUMBER(19),
        type VARCHAR2(4000 CHAR),
        data CLOB,
        meta CLOB,
        snapshot CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE folder_view_state (
        user_id VARCHAR2(255 CHAR) NOT NULL,
        folder_id VARCHAR2(255 CHAR) NOT NULL,
        state CLOB NOT NULL,
        revision NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (user_id, folder_id)
    )
    """,
    """
    CREATE TABLE function_history (
        id VARCHAR2(255 CHAR) NOT NULL,
        function_id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        snapshot CLOB NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        commit_message CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE function (
        id VARCHAR2(255 CHAR) NOT NULL,
        version_id VARCHAR2(255 CHAR),
        user_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR) NOT NULL,
        type VARCHAR2(4000 CHAR) NOT NULL,
        content CLOB,
        meta CLOB,
        valves CLOB,
        is_active SMALLINT,
        is_global SMALLINT,
        updated_at NUMBER(19),
        created_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE knowledge (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR),
        description CLOB,
        meta CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE memory (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        type VARCHAR2(255 CHAR) DEFAULT 'context',
        path CLOB,
        folder_id VARCHAR2(255 CHAR),
        content CLOB,
        meta CLOB,
        updated_at NUMBER(19),
        created_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE message_reaction (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        message_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR),
        created_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE message (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        app_id VARCHAR2(255 CHAR),
        channel_id VARCHAR2(255 CHAR),
        reply_to_id VARCHAR2(255 CHAR),
        parent_id VARCHAR2(255 CHAR),
        is_pinned SMALLINT NOT NULL,
        pinned_at NUMBER(19),
        pinned_by CLOB,
        content CLOB,
        data CLOB,
        meta CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE model_history (
        id VARCHAR2(255 CHAR) NOT NULL,
        model_id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        snapshot CLOB NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        commit_message CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE model (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        base_model_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR),
        params CLOB,
        meta CLOB,
        version_id VARCHAR2(255 CHAR),
        is_active SMALLINT,
        updated_at NUMBER(19),
        created_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE note (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        title CLOB,
        data CLOB,
        meta CLOB,
        folder_id VARCHAR2(255 CHAR),
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE oauth_session (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        provider VARCHAR2(255 CHAR) NOT NULL,
        token CLOB NOT NULL,
        expires_at NUMBER(19) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE prompt_history (
        id VARCHAR2(255 CHAR) NOT NULL,
        prompt_id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        snapshot CLOB NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        commit_message CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE "prompt" (
        id VARCHAR2(255 CHAR) NOT NULL,
        command VARCHAR2(255 CHAR),
        user_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR),
        content CLOB,
        data CLOB,
        meta CLOB,
        tags CLOB,
        is_active SMALLINT,
        version_id VARCHAR2(255 CHAR),
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE skill_history (
        id VARCHAR2(255 CHAR) NOT NULL,
        skill_id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        snapshot CLOB NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        commit_message CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE skill (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        name VARCHAR2(255 CHAR),
        description CLOB,
        content CLOB,
        data CLOB,
        version_id VARCHAR2(255 CHAR),
        meta CLOB,
        is_active SMALLINT,
        updated_at NUMBER(19),
        created_at NUMBER(19),
        PRIMARY KEY (id),
        UNIQUE (name)
    )
    """,
    """
    CREATE TABLE task (
        id VARCHAR2(255 CHAR) NOT NULL,
        folder_id VARCHAR2(255 CHAR) NOT NULL,
        "number" NUMBER(19) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        title CLOB NOT NULL,
        description CLOB,
        status VARCHAR2(4000 CHAR) NOT NULL,
        priority CLOB,
        assignee_id VARCHAR2(255 CHAR),
        due_date CLOB,
        status_at NUMBER(19) NOT NULL,
        status_durations CLOB,
        started_at NUMBER(19),
        completed_at NUMBER(19),
        canceled_at NUMBER(19),
        data CLOB,
        meta CLOB,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_task_folder_number UNIQUE (folder_id, "number")
    )
    """,
    """
    CREATE TABLE team (
        id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        user_id VARCHAR2(255 CHAR) NOT NULL,
        name VARCHAR2(4000 CHAR) NOT NULL,
        identifier VARCHAR2(255 CHAR),
        description CLOB,
        is_private SMALLINT NOT NULL,
        permissions CLOB,
        data CLOB,
        meta CLOB,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        archived_at NUMBER(19),
        archived_by VARCHAR2(4000 CHAR),
        deleted_at NUMBER(19),
        deleted_by VARCHAR2(4000 CHAR),
        PRIMARY KEY (id),
        CONSTRAINT fk_team_parent FOREIGN KEY(parent_id) REFERENCES team (id) ON DELETE SET NULL,
        UNIQUE (identifier)
    )
    """,
    """
    CREATE TABLE tool_history (
        id VARCHAR2(255 CHAR) NOT NULL,
        tool_id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        snapshot CLOB NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        commit_message CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE tool (
        id VARCHAR2(255 CHAR) NOT NULL,
        version_id VARCHAR2(255 CHAR),
        user_id VARCHAR2(255 CHAR),
        name VARCHAR2(4000 CHAR),
        content CLOB,
        specs CLOB,
        meta CLOB,
        valves CLOB,
        is_active SMALLINT DEFAULT 1 NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        created_at NUMBER(19),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE chat_message (
        id VARCHAR2(255 CHAR) NOT NULL,
        chat_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        role VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        content CLOB,
        output CLOB,
        model_id VARCHAR2(255 CHAR),
        files CLOB,
        sources CLOB,
        embeds CLOB,
        meta CLOB,
        done SMALLINT,
        status_history CLOB,
        error CLOB,
        usage CLOB,
        context_summary CLOB,
        data CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id),
        FOREIGN KEY(chat_id) REFERENCES chat (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE chat_file (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        chat_id VARCHAR2(255 CHAR) NOT NULL,
        message_id VARCHAR2(255 CHAR),
        file_id VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_chat_file_chat_file UNIQUE (chat_id, file_id),
        FOREIGN KEY(chat_id) REFERENCES chat (id) ON DELETE CASCADE,
        FOREIGN KEY(file_id) REFERENCES "file" (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE group_member (
        id VARCHAR2(255 CHAR) NOT NULL,
        group_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id),
        FOREIGN KEY(group_id) REFERENCES "group" (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE channel_file (
        id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        channel_id VARCHAR2(255 CHAR) NOT NULL,
        message_id VARCHAR2(255 CHAR),
        file_id VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_channel_file_channel_file UNIQUE (channel_id, file_id),
        FOREIGN KEY(channel_id) REFERENCES channel (id) ON DELETE CASCADE,
        FOREIGN KEY(message_id) REFERENCES message (id) ON DELETE CASCADE,
        FOREIGN KEY(file_id) REFERENCES "file" (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE knowledge_directory (
        id VARCHAR2(255 CHAR) NOT NULL,
        knowledge_id VARCHAR2(255 CHAR) NOT NULL,
        parent_id VARCHAR2(255 CHAR),
        name VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_knowledge_directory_knowledge_parent_name UNIQUE (knowledge_id, parent_id, name),
        FOREIGN KEY(knowledge_id) REFERENCES knowledge (id) ON DELETE CASCADE,
        FOREIGN KEY(parent_id) REFERENCES knowledge_directory (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE note_link (
        id VARCHAR2(255 CHAR) NOT NULL,
        source_note_id VARCHAR2(255 CHAR) NOT NULL,
        source_page_id VARCHAR2(255 CHAR) NOT NULL,
        source_block_id VARCHAR2(255 CHAR),
        target_note_id VARCHAR2(255 CHAR) NOT NULL,
        target_page_id VARCHAR2(255 CHAR),
        target_block_id VARCHAR2(255 CHAR),
        kind CLOB NOT NULL,
        context CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        FOREIGN KEY(source_note_id) REFERENCES note (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE note_history (
        id VARCHAR2(255 CHAR) NOT NULL,
        note_id VARCHAR2(255 CHAR) NOT NULL,
        page_id VARCHAR2(255 CHAR) NOT NULL,
        title CLOB NOT NULL,
        snapshot CLOB NOT NULL,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        FOREIGN KEY(note_id) REFERENCES note (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE shared_chat (
        id VARCHAR2(255 CHAR) NOT NULL,
        chat_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        title CLOB,
        chat CLOB,
        created_at NUMBER(19),
        updated_at NUMBER(19),
        PRIMARY KEY (id),
        FOREIGN KEY(chat_id) REFERENCES chat (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE task_history (
        id VARCHAR2(255 CHAR) NOT NULL,
        task_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR),
        field CLOB NOT NULL,
        old_value CLOB,
        new_value CLOB,
        old_name CLOB,
        new_name CLOB,
        created_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        FOREIGN KEY(task_id) REFERENCES task (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE team_member (
        id VARCHAR2(255 CHAR) NOT NULL,
        team_id VARCHAR2(255 CHAR) NOT NULL,
        user_id VARCHAR2(255 CHAR) NOT NULL,
        role VARCHAR2(4000 CHAR) NOT NULL,
        status VARCHAR2(4000 CHAR),
        invited_at NUMBER(19),
        invited_by VARCHAR2(4000 CHAR),
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_team_member_team_user UNIQUE (team_id, user_id),
        FOREIGN KEY(team_id) REFERENCES team (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE knowledge_file (
        id VARCHAR2(255 CHAR) NOT NULL,
        knowledge_id VARCHAR2(255 CHAR) NOT NULL,
        file_id VARCHAR2(255 CHAR) NOT NULL,
        directory_id VARCHAR2(255 CHAR),
        user_id VARCHAR2(255 CHAR) NOT NULL,
        created_at NUMBER(19) NOT NULL,
        updated_at NUMBER(19) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT uq_knowledge_file_knowledge_file UNIQUE (knowledge_id, file_id),
        FOREIGN KEY(knowledge_id) REFERENCES knowledge (id) ON DELETE CASCADE,
        FOREIGN KEY(file_id) REFERENCES "file" (id) ON DELETE CASCADE,
        FOREIGN KEY(directory_id) REFERENCES knowledge_directory (id) ON DELETE SET NULL
    )
    """,
)


def table_names():
    """Catalog names in creation order."""
    names = [statement.split('CREATE TABLE ', 1)[1].split()[0] for statement in DDL]
    return [name[1:-1] if name.startswith('"') else name.upper() for name in names]


def upgrade():
    opts = op.get_context().opts
    if not opts['adopt_existing']:
        for name, statement in zip(table_names(), DDL, strict=True):
            if name not in opts['resume_tables']:
                op.get_bind().exec_driver_sql(statement.strip())


def downgrade():
    raise RuntimeError('Oracle baseline downgrade is unsupported. Restore a verified backup.')
