/**
 * @file services/objectStorage.js
 * @brief 本地/MinIO 对象存储适配层。
 */
const fs = require('fs');
const path = require('path');
const Minio = require('minio');

const STORAGE_PROVIDER = String(process.env.STORAGE_PROVIDER || 'local').toLowerCase();
const MINIO_BUCKET = process.env.MINIO_BUCKET || 'contract-review';
const MINIO_REQUIRED = String(process.env.MINIO_REQUIRED || '').toLowerCase() === 'true';

let minioClient = null;
let bucketReady = false;

const isMinioEnabled = () => STORAGE_PROVIDER === 'minio';

const getMinioClient = () => {
    if (!minioClient) {
        minioClient = new Minio.Client({
            endPoint: process.env.MINIO_ENDPOINT || '127.0.0.1',
            port: Number(process.env.MINIO_PORT || 9000),
            useSSL: String(process.env.MINIO_USE_SSL || '').toLowerCase() === 'true',
            accessKey: process.env.MINIO_ACCESS_KEY || 'minioadmin',
            secretKey: process.env.MINIO_SECRET_KEY || 'minioadmin',
        });
    }
    return minioClient;
};

const ensureBucket = async () => {
    if (!isMinioEnabled() || bucketReady) return;
    const client = getMinioClient();
    const exists = await client.bucketExists(MINIO_BUCKET).catch(() => false);
    if (!exists) await client.makeBucket(MINIO_BUCKET, process.env.MINIO_REGION || 'us-east-1');
    bucketReady = true;
};

const checkStorageHealth = async () => {
    if (!isMinioEnabled()) return { provider: STORAGE_PROVIDER, status: 'ok' };
    await ensureBucket();
    const exists = await getMinioClient().bucketExists(MINIO_BUCKET);
    return { provider: STORAGE_PROVIDER, status: exists ? 'ok' : 'degraded', bucket: MINIO_BUCKET };
};

const buildObjectKey = ({ tenantId, contractId, filename }) => {
    const safeName = path.basename(filename || 'contract.bin').replace(/[^a-zA-Z0-9.\-_]/g, '_');
    return `${tenantId || 'default'}/contracts/${contractId || 'pending'}/${Date.now()}-${safeName}`;
};

const putFile = async ({ filePath, objectKey, contentType }) => {
    if (!isMinioEnabled()) return null;
    await ensureBucket();
    const stat = await fs.promises.stat(filePath);
    await getMinioClient().fPutObject(MINIO_BUCKET, objectKey, filePath, {
        'Content-Type': contentType || 'application/octet-stream',
    });
    return { provider: 'minio', bucket: MINIO_BUCKET, objectKey, size: stat.size };
};

const getObjectStream = async ({ provider, bucket, objectKey, localPath }) => {
    if (provider === 'minio' && objectKey) {
        await ensureBucket();
        return getMinioClient().getObject(bucket || MINIO_BUCKET, objectKey);
    }
    return fs.createReadStream(localPath);
};

const statObject = async ({ provider, bucket, objectKey, localPath }) => {
    if (provider === 'minio' && objectKey) {
        await ensureBucket();
        const stat = await getMinioClient().statObject(bucket || MINIO_BUCKET, objectKey);
        return {
            provider: 'minio',
            bucket: bucket || MINIO_BUCKET,
            objectKey,
            size: stat.size,
            etag: stat.etag,
            lastModified: stat.lastModified,
            contentType: stat.metaData?.['content-type'],
            exists: true,
        };
    }
    const stat = await fs.promises.stat(localPath);
    return {
        provider: 'local',
        objectKey: localPath,
        size: stat.size,
        lastModified: stat.mtime,
        exists: true,
    };
};

const presignedGetUrl = async ({ provider, bucket, objectKey, expiresSeconds = 300 }) => {
    if (provider !== 'minio' || !objectKey) return null;
    await ensureBucket();
    return getMinioClient().presignedGetObject(bucket || MINIO_BUCKET, objectKey, Number(expiresSeconds || 300));
};

const removeObject = async ({ provider, bucket, objectKey }) => {
    if (provider !== 'minio' || !objectKey) return;
    await ensureBucket();
    await getMinioClient().removeObject(bucket || MINIO_BUCKET, objectKey).catch(() => {});
};

module.exports = {
    STORAGE_PROVIDER,
    MINIO_BUCKET,
    MINIO_REQUIRED,
    isMinioEnabled,
    checkStorageHealth,
    buildObjectKey,
    putFile,
    getObjectStream,
    statObject,
    presignedGetUrl,
    removeObject,
};
